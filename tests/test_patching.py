import unittest
from app.domain.enums import PatchRiskLevel, PatchStatus
from app.domain.models import InstalledVersionInfo
from app.application.patch_service import PatchManagementService

class TestPatchManagementService(unittest.TestCase):

    def setUp(self):
        self.service = PatchManagementService()

    def test_compliant_device_assessment(self):
        approved = self.service._get_approved_baseline()
        ass = self.service.assess_device("compliant-dev", approved)
        self.assertEqual(ass.status, PatchStatus.COMPLIANT)
        self.assertEqual(ass.risk_level, PatchRiskLevel.LOW)
        self.assertEqual(ass.risk_score, 0)
        self.assertEqual(len(ass.diff_summary), 0)

    def test_outdated_device_risk_ranking(self):
        # Driver mismatch (40 pts) + OS mismatch (30 pts) = 70 pts -> CRITICAL
        installed = InstalledVersionInfo(
            os_version="Windows 10 Build 19045.3803",
            firmware_version="UEFI-v2.9.4",
            network_driver_version="Intel-Wi-Fi-21.90.0.1"
        )
        ass = self.service.assess_device("outdated-dev", installed)
        self.assertEqual(ass.status, PatchStatus.OUTDATED)
        self.assertEqual(ass.risk_level, PatchRiskLevel.CRITICAL)
        self.assertGreaterEqual(ass.risk_score, 50)
        self.assertEqual(len(ass.diff_summary), 2)

    def test_scheduled_deployment_healthy(self):
        ass = self.service.schedule_patch("dev-eng-101", "Window-2AM")
        self.assertEqual(ass.status, PatchStatus.SCHEDULED)

        deployed = self.service.deploy_patch_simulated("dev-eng-101", simulate_health_drop=False)
        self.assertEqual(deployed.status, PatchStatus.VERIFIED_HEALTHY)
        self.assertEqual(deployed.risk_score, 0)
        self.assertGreater(deployed.health_score_post_patch, 90.0)

    def test_forced_health_drop_triggers_rollback_tc009(self):
        # TC-009: Patch deployment causes forced health drop in simulation -> auto-rollback
        ass = self.service.schedule_patch("dev-lab-301", "Window-Emergency")
        self.assertEqual(ass.status, PatchStatus.SCHEDULED)

        rolled_back = self.service.deploy_patch_simulated("dev-lab-301", simulate_health_drop=True)
        self.assertEqual(rolled_back.status, PatchStatus.ROLLED_BACK)
        self.assertIsNotNone(rolled_back.rollback_at)
        self.assertIn("AUTOMATIC ROLLBACK EXECUTED", rolled_back.notes)

if __name__ == "__main__":
    unittest.main()

