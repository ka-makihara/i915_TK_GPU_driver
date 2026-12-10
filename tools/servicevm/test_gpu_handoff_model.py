"""Host-only tests for the proposed GPU handoff order; no hardware access."""
import unittest

from gpu_handoff_model import (
    Evidence,
    HandoffModel,
    Step,
    execute_handoff,
)


IDENTITY = ("boot-1", "vm-generation-1", "User_VM_Core1", "0000:00:02.0",
            "mapping-generation-1", 0x40000000, 0x800000,
            0x02000000, 0x800000)
NORMAL_PATH = (
    (Step.VM_STOPPED_BACKING_RETAINED, {"vm_stopped", "backing_retained"}),
    (Step.NORMAL_TERMINAL, {"normal_terminal"}),
    (Step.SUBMISSIONS_BLOCKED, {"submissions_blocked"}),
    (Step.GPU_QUIESCED, {
        "all_requests_retired",
        "all_engines_stopped",
        "firmware_dma_stopped",
        "forcewake_release_ack",
        "backing_retained",
    }),
    (Step.PASSTHROUGH_DEASSIGNED,
     {"deassign_accepted", "backing_retained"}),
    (Step.IOMMU_INVALIDATED, {"iommu_invalidated", "backing_retained"}),
    (Step.GGTT_INVALIDATED, {"ggtt_invalidated", "backing_retained"}),
    (Step.PCI_RESET, {"pci_reset", "backing_retained"}),
    (Step.VM_DESTROYED_BACKING_RETAINED,
     {"hypervisor_vm_destroyed", "backing_retained"}),
    (Step.BACKING_ZEROED, {"backing_zeroed", "backing_retained"}),
    (Step.CPU_ALIAS_UNMAPPED, {"cpu_alias_unmapped", "backing_retained"}),
    (Step.HSM_UNPIN_FINALIZED, {"hsm_unpin_finalized"}),
    (Step.DM_CONTEXT_CLOSED, {"dm_context_closed"}),
)


def model():
    return HandoffModel(*IDENTITY)


def evidence(checks, identity=IDENTITY):
    return Evidence(*identity, frozenset(checks))


class MockOperations:
    methods = (
        "stop_vm_keep_backing",
        "observe_normal_terminal",
        "block_submissions",
        "verify_gpu_quiescence",
        "deassign_passthrough",
        "invalidate_iommu",
        "invalidate_ggtt",
        "reset_pci_device",
        "destroy_vm_deferred",
        "zero_backing",
        "unmap_cpu_alias",
        "finalize_hsm_unpin",
        "close_dm_context",
    )

    def __init__(self, fail_at=None, missing_check_at=None,
                 wrong_identity_at=None):
        self.fail_at = fail_at
        self.missing_check_at = missing_check_at
        self.wrong_identity_at = wrong_identity_at
        self.calls = []
        self.vm_stopped = False
        self.submissions_blocked = False
        self.gpu_quiesced = False
        self.deassign_accepted = False
        self.iommu_invalidated = False
        self.ggtt_invalidated = False
        self.pci_reset = False
        self.hypervisor_vm_destroyed = False
        self.backing_zeroed = False
        self.cpu_alias_unmapped = False
        self.pins_retained = True
        self.dm_context_closed = False

    def __getattr__(self, name):
        if name not in self.methods:
            raise AttributeError(name)
        index = self.methods.index(name)
        step, checks = NORMAL_PATH[index]

        def operation(identity):
            self.calls.append(step)
            self._assert_preconditions(step)
            if self.fail_at == step:
                return None
            if self.missing_check_at and self.missing_check_at[0] == step:
                return evidence(checks - {self.missing_check_at[1]}, identity)
            if self.wrong_identity_at == step:
                wrong_identity = ("boot-other", *IDENTITY[1:])
                return evidence(checks, wrong_identity)
            self._apply_success(step)
            return evidence(checks, identity)

        return operation

    def _assert_preconditions(self, step):
        assert self.pins_retained or step is Step.DM_CONTEXT_CLOSED
        if step is Step.GPU_QUIESCED:
            assert self.vm_stopped and self.submissions_blocked
        elif step is Step.PASSTHROUGH_DEASSIGNED:
            assert self.vm_stopped and self.gpu_quiesced
        elif step is Step.IOMMU_INVALIDATED:
            assert self.deassign_accepted
        elif step is Step.GGTT_INVALIDATED:
            assert self.iommu_invalidated
        elif step is Step.PCI_RESET:
            assert (self.deassign_accepted and self.iommu_invalidated and
                    self.ggtt_invalidated)
        elif step is Step.VM_DESTROYED_BACKING_RETAINED:
            assert self.pci_reset
        elif step is Step.BACKING_ZEROED:
            assert self.hypervisor_vm_destroyed
        elif step is Step.CPU_ALIAS_UNMAPPED:
            assert self.backing_zeroed
        elif step is Step.HSM_UNPIN_FINALIZED:
            assert self.backing_zeroed and self.cpu_alias_unmapped
        elif step is Step.DM_CONTEXT_CLOSED:
            assert not self.pins_retained

    def _apply_success(self, step):
        if step is Step.VM_STOPPED_BACKING_RETAINED:
            self.vm_stopped = True
        elif step is Step.SUBMISSIONS_BLOCKED:
            self.submissions_blocked = True
        elif step is Step.GPU_QUIESCED:
            self.gpu_quiesced = True
        elif step is Step.PASSTHROUGH_DEASSIGNED:
            self.deassign_accepted = True
        elif step is Step.IOMMU_INVALIDATED:
            self.iommu_invalidated = True
        elif step is Step.GGTT_INVALIDATED:
            self.ggtt_invalidated = True
        elif step is Step.PCI_RESET:
            self.pci_reset = True
        elif step is Step.VM_DESTROYED_BACKING_RETAINED:
            self.hypervisor_vm_destroyed = True
        elif step is Step.BACKING_ZEROED:
            self.backing_zeroed = True
        elif step is Step.CPU_ALIAS_UNMAPPED:
            self.cpu_alias_unmapped = True
        elif step is Step.HSM_UNPIN_FINALIZED:
            self.pins_retained = False
        elif step is Step.DM_CONTEXT_CLOSED:
            self.dm_context_closed = True


class HandoffModelTest(unittest.TestCase):
    def test_evidence_is_deeply_immutable_and_well_formed(self):
        with self.assertRaisesRegex(ValueError, "immutable set"):
            Evidence(*IDENTITY, {"normal_terminal"})
        with self.assertRaisesRegex(ValueError, "identity fields"):
            Evidence("", *IDENTITY[1:], frozenset())
        with self.assertRaisesRegex(ValueError, "GPA range"):
            Evidence(*IDENTITY[:5], True, IDENTITY[6], *IDENTITY[7:],
                     frozenset())
        with self.assertRaisesRegex(ValueError, "checks"):
            Evidence(*IDENTITY, frozenset({"normal_terminal", 1}))

    def test_malformed_evidence_quarantines_without_raising(self):
        handoff = model()
        self.assertTrue(handoff.advance(
            Step.VM_STOPPED_BACKING_RETAINED,
            evidence(NORMAL_PATH[0][1]),
        ))
        self.assertFalse(handoff.advance(Step.NORMAL_TERMINAL, object()))
        self.assertTrue(handoff.quarantined)
        self.assertEqual(handoff.failure,
                         "missing or malformed generation evidence")
        self.assertFalse(handoff.next_vm_permitted)

    def test_complete_order_allows_next_vm(self):
        handoff = model()
        for step, checks in NORMAL_PATH:
            with self.subTest(step=step):
                self.assertTrue(handoff.advance(step, evidence(checks)))
                if step is not Step.DM_CONTEXT_CLOSED:
                    self.assertFalse(handoff.next_vm_permitted)
        self.assertTrue(handoff.next_vm_permitted)
        self.assertFalse(handoff.quarantined)

    def test_missing_evidence_quarantines_at_every_boundary(self):
        for failed_index, (step, checks) in enumerate(NORMAL_PATH):
            with self.subTest(step=step):
                handoff = model()
                for prior_step, prior_checks in NORMAL_PATH[:failed_index]:
                    self.assertTrue(
                        handoff.advance(prior_step, evidence(prior_checks))
                    )
                missing = next(iter(checks))
                self.assertFalse(
                    handoff.advance(step, evidence(checks - {missing}))
                )
                self.assertTrue(handoff.quarantined)
                self.assertIsNotNone(handoff.failure)
                self.assertFalse(handoff.next_vm_permitted)
                self.assertFalse(
                    handoff.advance(
                        Step.DM_CONTEXT_CLOSED, evidence({"dm_context_closed"})
                    )
                )

    def test_wrong_generation_quarantines(self):
        handoff = model()
        self.assertTrue(
            handoff.advance(
                Step.VM_STOPPED_BACKING_RETAINED,
                evidence({"vm_stopped", "backing_retained"}),
            )
        )
        wrong_identity = ("boot-2", *IDENTITY[1:])
        self.assertFalse(
            handoff.advance(
                Step.NORMAL_TERMINAL,
                evidence({"normal_terminal"}, wrong_identity),
            )
        )
        self.assertTrue(handoff.quarantined)
        self.assertFalse(handoff.next_vm_permitted)

    def test_out_of_order_step_quarantines(self):
        handoff = model()
        self.assertFalse(
            handoff.advance(
                Step.PCI_RESET,
                evidence({"pci_reset"}),
            )
        )
        self.assertTrue(handoff.quarantined)
        self.assertFalse(handoff.next_vm_permitted)

    def test_non_normal_terminal_cannot_advance(self):
        handoff = model()
        self.assertTrue(
            handoff.advance(
                Step.VM_STOPPED_BACKING_RETAINED,
                evidence({"vm_stopped", "backing_retained"}),
            )
        )
        self.assertFalse(
            handoff.advance(Step.NORMAL_TERMINAL, evidence({"gpu_error"}))
        )
        self.assertTrue(handoff.quarantined)
        self.assertFalse(handoff.next_vm_permitted)

    def test_identity_is_required(self):
        with self.assertRaises(ValueError):
            HandoffModel("", *IDENTITY[1:])
        with self.assertRaises(ValueError):
            HandoffModel(1, *IDENTITY[1:])
        with self.assertRaises(ValueError):
            HandoffModel(*IDENTITY[:4], "", *IDENTITY[5:])
        for base, size in ((-4096, 4096), (0, 0), (1, 4096),
                           (0, 1), ((1 << 64) - 4096, 8192)):
            with self.subTest(base=base, size=size):
                with self.assertRaises(ValueError):
                    HandoffModel(*IDENTITY[:5], base, size, *IDENTITY[7:])
        for base, size in ((-4096, 4096), (0, 0), (1, 4096),
                           (0, 1), ((1 << 32) - 4096, 8192)):
            with self.subTest(ggtt_base=base, ggtt_size=size):
                with self.assertRaises(ValueError):
                    HandoffModel(*IDENTITY[:7], base, size)

    def test_mapping_identity_mismatch_quarantines(self):
        for wrong in (
            (*IDENTITY[:4], "mapping-generation-other", *IDENTITY[5:]),
            (*IDENTITY[:5], IDENTITY[5] + 4096, *IDENTITY[6:]),
            (*IDENTITY[:6], IDENTITY[6] - 4096, *IDENTITY[7:]),
        ):
            with self.subTest(identity=wrong):
                handoff = model()
                for step, checks in NORMAL_PATH[:5]:
                    self.assertTrue(handoff.advance(step, evidence(checks)))
                step, checks = NORMAL_PATH[5]
                self.assertFalse(handoff.advance(step, evidence(checks, wrong)))
                self.assertTrue(handoff.quarantined)
                self.assertFalse(handoff.next_vm_permitted)

    def test_32m_ggtt_range_mismatch_quarantines_before_reset(self):
        identity = (*IDENTITY[:5], 0x40000000, 0x02000000,
                    0x04000000, 0x02000000)
        handoff = HandoffModel(*identity)
        for step, checks in NORMAL_PATH:
            self.assertTrue(handoff.advance(step, evidence(checks, identity)))
        self.assertTrue(handoff.next_vm_permitted)
        for wrong in (
            (*identity[:7], 0x02000000, identity[8]),
            (*identity[:8], 0x00800000),
        ):
            with self.subTest(identity=wrong):
                handoff = HandoffModel(*identity)
                for step, checks in NORMAL_PATH[:6]:
                    self.assertTrue(handoff.advance(step, evidence(checks, identity)))
                step, checks = NORMAL_PATH[6]
                self.assertFalse(handoff.advance(step, evidence(checks, wrong)))
                self.assertTrue(handoff.quarantined)
                self.assertFalse(handoff.next_vm_permitted)
                self.assertFalse(handoff.advance(
                    Step.PCI_RESET, evidence(NORMAL_PATH[7][1], identity)))

    def test_executor_runs_only_verified_normal_order(self):
        handoff = model()
        operations = MockOperations()
        self.assertTrue(execute_handoff(handoff, operations))
        self.assertEqual(operations.calls, [step for step, _ in NORMAL_PATH])
        self.assertTrue(handoff.next_vm_permitted)
        self.assertFalse(operations.pins_retained)
        self.assertTrue(operations.dm_context_closed)

    def test_executor_stops_at_each_failed_operation(self):
        for failed_index, (failed_step, _) in enumerate(NORMAL_PATH):
            with self.subTest(step=failed_step):
                handoff = model()
                operations = MockOperations(fail_at=failed_step)
                self.assertFalse(execute_handoff(handoff, operations))
                self.assertEqual(
                    operations.calls,
                    [step for step, _ in NORMAL_PATH[:failed_index + 1]],
                )
                self.assertTrue(handoff.quarantined)
                self.assertFalse(handoff.next_vm_permitted)
                self.assertEqual(
                    operations.pins_retained,
                    failed_index < len(NORMAL_PATH) - 1,
                )
                self.assertFalse(operations.dm_context_closed)

    def test_executor_never_retries_quarantined_or_partially_advanced_model(self):
        handoff = model()
        operations = MockOperations(fail_at=Step.IOMMU_INVALIDATED)
        self.assertFalse(execute_handoff(handoff, operations))
        first_calls, first_failure = operations.calls[:], handoff.failure
        self.assertFalse(execute_handoff(handoff, operations))
        self.assertEqual(operations.calls, first_calls)
        self.assertEqual(handoff.failure, first_failure)

        handoff = model()
        self.assertTrue(handoff.advance(NORMAL_PATH[0][0],
                                        evidence(NORMAL_PATH[0][1])))
        operations = MockOperations()
        self.assertFalse(execute_handoff(handoff, operations))
        self.assertEqual(operations.calls, [])
        self.assertTrue(handoff.quarantined)

        handoff = model()
        operations = MockOperations()
        self.assertTrue(execute_handoff(handoff, operations))
        first_calls = operations.calls[:]
        self.assertFalse(execute_handoff(handoff, operations))
        self.assertEqual(operations.calls, first_calls)
        self.assertTrue(handoff.quarantined)
        self.assertFalse(handoff.next_vm_permitted)

    def test_executor_quarantines_and_propagates_operation_exceptions(self):
        for failed_step in (Step.GPU_QUIESCED, Step.IOMMU_INVALIDATED,
                            Step.CPU_ALIAS_UNMAPPED):
            with self.subTest(step=failed_step):
                handoff = model()
                operations = MockOperations()
                method = operations.methods[
                    next(i for i, (step, _) in enumerate(NORMAL_PATH)
                         if step is failed_step)]

                def raise_error(identity):
                    operations.calls.append(failed_step)
                    raise RuntimeError("operation outcome uncertain")

                setattr(operations, method, raise_error)
                with self.assertRaisesRegex(RuntimeError, "outcome uncertain"):
                    execute_handoff(handoff, operations)
                self.assertEqual(operations.calls[-1], failed_step)
                self.assertTrue(handoff.quarantined)
                self.assertEqual(handoff.failure, "handoff execution interrupted")
                self.assertFalse(handoff.next_vm_permitted)
                first_calls = operations.calls[:]
                self.assertFalse(execute_handoff(handoff, operations))
                self.assertEqual(operations.calls, first_calls)

    def test_executor_reentry_never_calls_nested_operations(self):
        handoff = model()
        operations = MockOperations()
        nested = MockOperations()

        def reenter(identity):
            operations.calls.append(Step.VM_STOPPED_BACKING_RETAINED)
            self.assertFalse(execute_handoff(handoff, nested))
            return evidence(NORMAL_PATH[0][1], identity)

        operations.stop_vm_keep_backing = reenter
        self.assertFalse(execute_handoff(handoff, operations))
        self.assertEqual(operations.calls, [Step.VM_STOPPED_BACKING_RETAINED])
        self.assertEqual(nested.calls, [])
        self.assertTrue(handoff.quarantined)
        self.assertFalse(handoff.next_vm_permitted)

    def test_callback_cannot_advance_model_directly(self):
        for index in (0, 9):
            with self.subTest(step=NORMAL_PATH[index][0]):
                handoff = model()
                operations = MockOperations()
                step, checks = NORMAL_PATH[index]
                method = operations.methods[index]

                def reenter(identity):
                    operations.calls.append(step)
                    self.assertFalse(handoff.advance(step, evidence(checks, identity)))
                    return evidence(checks, identity)

                setattr(operations, method, reenter)
                self.assertFalse(execute_handoff(handoff, operations))
                self.assertEqual(operations.calls,
                                 [item[0] for item in NORMAL_PATH[:index + 1]])
                self.assertEqual(handoff.failure,
                                 "direct advance during handoff execution")
                self.assertTrue(handoff.quarantined)
                self.assertFalse(handoff.next_vm_permitted)

    def test_executor_quarantines_missing_operation(self):
        handoff = model()
        operations = MockOperations()
        operations.methods = operations.methods[:2]
        with self.assertRaises(AttributeError):
            execute_handoff(handoff, operations)
        self.assertEqual(operations.calls,
                         [Step.VM_STOPPED_BACKING_RETAINED, Step.NORMAL_TERMINAL])
        self.assertTrue(handoff.quarantined)
        self.assertFalse(handoff.next_vm_permitted)

    def test_submit_block_failure_stops_before_quiescence_or_detach(self):
        handoff = model()
        operations = MockOperations(fail_at=Step.SUBMISSIONS_BLOCKED)
        self.assertFalse(execute_handoff(handoff, operations))
        self.assertEqual(
            operations.calls,
            [Step.VM_STOPPED_BACKING_RETAINED, Step.NORMAL_TERMINAL,
             Step.SUBMISSIONS_BLOCKED],
        )
        self.assertFalse(operations.gpu_quiesced)
        self.assertFalse(operations.deassign_accepted)
        self.assertTrue(operations.pins_retained)
        self.assertFalse(handoff.next_vm_permitted)

    def test_retirement_and_forcewake_evidence_are_independent_gates(self):
        required_checks = NORMAL_PATH[
            next(i for i, (step, _) in enumerate(NORMAL_PATH)
                 if step is Step.GPU_QUIESCED)
        ][1]
        for missing_check in required_checks:
            with self.subTest(missing_check=missing_check):
                handoff = model()
                operations = MockOperations(
                    missing_check_at=(Step.GPU_QUIESCED, missing_check)
                )
                self.assertFalse(execute_handoff(handoff, operations))
                self.assertEqual(operations.calls[-1], Step.GPU_QUIESCED)
                self.assertFalse(operations.gpu_quiesced)
                self.assertFalse(operations.deassign_accepted)
                self.assertTrue(operations.pins_retained)
                self.assertFalse(operations.dm_context_closed)
                self.assertTrue(handoff.quarantined)

    def test_invalidation_and_reset_failures_block_vm_destroy(self):
        for failed_step in (Step.IOMMU_INVALIDATED, Step.GGTT_INVALIDATED,
                            Step.PCI_RESET):
            with self.subTest(step=failed_step):
                handoff = model()
                operations = MockOperations(fail_at=failed_step)
                self.assertFalse(execute_handoff(handoff, operations))
                self.assertEqual(operations.calls[-1], failed_step)
                self.assertNotIn(
                    Step.VM_DESTROYED_BACKING_RETAINED, operations.calls
                )
                self.assertNotIn(Step.BACKING_ZEROED, operations.calls)
                self.assertNotIn(Step.CPU_ALIAS_UNMAPPED, operations.calls)
                self.assertNotIn(Step.HSM_UNPIN_FINALIZED, operations.calls)
                self.assertNotIn(Step.DM_CONTEXT_CLOSED, operations.calls)
                self.assertTrue(operations.pins_retained)
                self.assertFalse(handoff.next_vm_permitted)

    def test_owner_generation_mismatch_at_retirement_gate_quarantines(self):
        handoff = model()
        operations = MockOperations(wrong_identity_at=Step.GPU_QUIESCED)
        self.assertFalse(execute_handoff(handoff, operations))
        self.assertEqual(operations.calls[-1], Step.GPU_QUIESCED)
        self.assertFalse(operations.deassign_accepted)
        self.assertTrue(operations.pins_retained)
        self.assertTrue(handoff.quarantined)

    def test_zero_and_unmap_failures_keep_backing_pinned(self):
        for failed_step in (Step.BACKING_ZEROED, Step.CPU_ALIAS_UNMAPPED):
            with self.subTest(step=failed_step):
                handoff = model()
                operations = MockOperations(fail_at=failed_step)
                self.assertFalse(execute_handoff(handoff, operations))
                self.assertTrue(operations.hypervisor_vm_destroyed)
                self.assertTrue(operations.pins_retained)
                self.assertFalse(operations.dm_context_closed)
                self.assertNotIn(Step.HSM_UNPIN_FINALIZED, operations.calls)
                if failed_step is Step.BACKING_ZEROED:
                    self.assertFalse(operations.backing_zeroed)
                    self.assertFalse(operations.cpu_alias_unmapped)
                else:
                    self.assertTrue(operations.backing_zeroed)
                    self.assertFalse(operations.cpu_alias_unmapped)

    def test_iommu_failure_after_deassign_blocks_reset_and_destroy(self):
        handoff = model()
        operations = MockOperations(fail_at=Step.IOMMU_INVALIDATED)
        self.assertFalse(execute_handoff(handoff, operations))
        self.assertTrue(operations.deassign_accepted)
        self.assertFalse(operations.iommu_invalidated)
        self.assertNotIn(Step.PCI_RESET, operations.calls)
        self.assertNotIn(Step.VM_DESTROYED_BACKING_RETAINED, operations.calls)
        self.assertTrue(operations.pins_retained)
        self.assertFalse(handoff.next_vm_permitted)

    def test_pci_reset_failure_blocks_vm_destroy_and_memory_cleanup(self):
        handoff = model()
        operations = MockOperations(fail_at=Step.PCI_RESET)
        self.assertFalse(execute_handoff(handoff, operations))
        self.assertTrue(operations.iommu_invalidated)
        self.assertFalse(operations.hypervisor_vm_destroyed)
        self.assertNotIn(Step.VM_DESTROYED_BACKING_RETAINED, operations.calls)
        self.assertNotIn(Step.BACKING_ZEROED, operations.calls)
        self.assertTrue(operations.pins_retained)
        self.assertFalse(handoff.next_vm_permitted)


if __name__ == "__main__":
    unittest.main()
