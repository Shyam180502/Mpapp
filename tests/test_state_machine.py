import unittest
from app.domain.enums import FaultStateEnum, TriggerType
from app.domain.state_machine import HysteresisStateMachine

class TestHysteresisStateMachine(unittest.TestCase):

    def setUp(self):
        self.sm = HysteresisStateMachine(failures_to_confirm=3, healthy_to_resolve=2)
        self.eval_rec = self.sm.create_initial_evaluation(TriggerType.PHYSICAL_LINK)

    def test_initial_state_is_healthy(self):
        self.assertEqual(self.eval_rec.current_state, FaultStateEnum.HEALTHY)
        self.assertEqual(self.eval_rec.consecutive_failures, 0)
        self.assertEqual(self.eval_rec.consecutive_healthy, 0)

    def test_single_failure_transitions_to_suspect(self):
        # 1st failure
        rec, changed = self.sm.transition(self.eval_rec, is_healthy=False, detail="Link drop 1")
        self.assertTrue(changed)
        self.assertEqual(rec.current_state, FaultStateEnum.SUSPECT)
        self.assertEqual(rec.consecutive_failures, 1)

    def test_transient_flap_suppression_tc007(self):
        # TC-007: Brief link flap shorter than confirmation threshold (1 or 2 failures then recovers)
        rec, _ = self.sm.transition(self.eval_rec, is_healthy=False)
        self.assertEqual(rec.current_state, FaultStateEnum.SUSPECT)

        rec, _ = self.sm.transition(self.eval_rec, is_healthy=False)
        self.assertEqual(rec.current_state, FaultStateEnum.SUSPECT)
        self.assertEqual(rec.consecutive_failures, 2)

        # Recovers before 3rd failure
        rec, changed = self.sm.transition(self.eval_rec, is_healthy=True)
        self.assertTrue(changed)
        self.assertEqual(rec.current_state, FaultStateEnum.HEALTHY)
        self.assertEqual(rec.consecutive_failures, 0)
        self.assertEqual(rec.consecutive_healthy, 1)

    def test_three_consecutive_failures_confirms_fault_tc001(self):
        # TC-001: 3 failed cycles -> CONFIRMED
        self.sm.transition(self.eval_rec, is_healthy=False)  # 1 -> SUSPECT
        self.sm.transition(self.eval_rec, is_healthy=False)  # 2 -> SUSPECT
        rec, changed = self.sm.transition(self.eval_rec, is_healthy=False)  # 3 -> CONFIRMED

        self.assertTrue(changed)
        self.assertEqual(rec.current_state, FaultStateEnum.CONFIRMED)
        self.assertEqual(rec.consecutive_failures, 3)

    def test_two_consecutive_healthy_cycles_resolves_fault(self):
        # Drive to CONFIRMED
        for _ in range(3):
            self.sm.transition(self.eval_rec, is_healthy=False)
        self.assertEqual(self.eval_rec.current_state, FaultStateEnum.CONFIRMED)

        # 1st healthy cycle -> still CONFIRMED (resolving in progress)
        rec, changed = self.sm.transition(self.eval_rec, is_healthy=True)
        self.assertFalse(changed)
        self.assertEqual(rec.current_state, FaultStateEnum.CONFIRMED)
        self.assertEqual(rec.consecutive_healthy, 1)

        # 2nd healthy cycle -> RESOLVED!
        rec, changed = self.sm.transition(self.eval_rec, is_healthy=True)
        self.assertTrue(changed)
        self.assertEqual(rec.current_state, FaultStateEnum.RESOLVED)
        self.assertEqual(rec.consecutive_healthy, 2)

    def test_overall_state_computation(self):
        evals = {
            TriggerType.PHYSICAL_LINK: self.sm.create_initial_evaluation(TriggerType.PHYSICAL_LINK),
            TriggerType.DEFAULT_GATEWAY: self.sm.create_initial_evaluation(TriggerType.DEFAULT_GATEWAY),
        }
        self.assertEqual(self.sm.compute_overall_device_state(evals), FaultStateEnum.HEALTHY)

        # Make one suspect
        self.sm.transition(evals[TriggerType.PHYSICAL_LINK], is_healthy=False)
        self.assertEqual(self.sm.compute_overall_device_state(evals), FaultStateEnum.SUSPECT)

        # Confirm it
        self.sm.transition(evals[TriggerType.PHYSICAL_LINK], is_healthy=False)
        self.sm.transition(evals[TriggerType.PHYSICAL_LINK], is_healthy=False)
        self.assertEqual(self.sm.compute_overall_device_state(evals), FaultStateEnum.CONFIRMED)

if __name__ == "__main__":
    unittest.main()

