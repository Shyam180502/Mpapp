import unittest
from app.domain.enums import TriggerType, RootCauseScope, RecoveryStatus, IncidentStatus
from app.domain.models import Incident
from app.application.recovery_service import RecoveryService

class TestRecoveryService(unittest.TestCase):

    def setUp(self):
        self.service = RecoveryService()
        self.incident = Incident(
            id="INC-TEST01",
            scope=RootCauseScope.HOST,
            root_cause="Host DHCP lease fault",
            trigger_type=TriggerType.DHCP_LEASE,
            vlan_id=10,
            affected_device_ids=["dev-eng-101"]
        )

    def test_first_recovery_attempt_succeeds(self):
        attempt = self.service.execute_recovery(self.incident, "dev-eng-101")
        self.assertEqual(attempt.status, RecoveryStatus.SUCCESS)
        self.assertEqual(attempt.attempt_number, 1)
        self.assertEqual(attempt.max_retries, 3)
        self.assertIn("SAFE SANDBOX", attempt.output_message)

    def test_recovery_cooldown_enforcement(self):
        # Attempt 1
        att1 = self.service.execute_recovery(self.incident, "dev-eng-101")
        self.assertEqual(att1.status, RecoveryStatus.SUCCESS)

        # Immediate Attempt 2 should be held in cooldown
        att2 = self.service.execute_recovery(self.incident, "dev-eng-101")
        self.assertEqual(att2.status, RecoveryStatus.SKIPPED_COOLDOWN)
        self.assertIn("held in cooldown", att2.output_message)

    def test_bounded_retry_exhaustion_and_escalation_tc008(self):
        # TC-008: Recovery repeatedly fails until retry limit (3) is reached, then escalates
        dev_id = "dev-eng-101"
        key = (dev_id, TriggerType.DHCP_LEASE)

        # Simulate 3 attempts by resetting cooldown in test
        for i in range(1, 4):
            self.service.last_attempt_time[key] = 0.0  # bypass cooldown for test
            att = self.service.execute_recovery(self.incident, dev_id)
            self.assertEqual(att.status, RecoveryStatus.SUCCESS)
            self.assertEqual(att.attempt_number, i)

        # 4th attempt exceeds max_retries (3) -> ESCALATED
        self.service.last_attempt_time[key] = 0.0
        att_escalated = self.service.execute_recovery(self.incident, dev_id)
        self.assertEqual(att_escalated.status, RecoveryStatus.ESCALATED)
        self.assertEqual(self.incident.status, IncidentStatus.ESCALATED)
        self.assertIn("budget (3 attempts) exhausted", att_escalated.output_message)

if __name__ == "__main__":
    unittest.main()

