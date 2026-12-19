from datetime import datetime, timezone
from typing import Dict, List, Optional
from app.domain.enums import PatchRiskLevel, PatchStatus
from app.domain.models import InstalledVersionInfo, PatchAssessment
from app.core.config import settings
from app.core.logging import logger

def utcnow():
    return datetime.now(timezone.utc)

class PatchManagementService:
    """
    Integrated Patch Management Engine (FR-PAT-001 to FR-PAT-008):
    - Inventories OS, firmware, and network driver versions.
    - Compares observed versions against the approved baseline in YAML.
    - Ranks identified patch gaps by risk score.
    - Deploys patches in a scheduled maintenance window (simulated environment only).
    - Performs health verification post-deployment.
    - Automatically initiates ROLLBACK if post-deployment health drops below threshold (TC-009).
    """

    def __init__(self):
        self.assessments: Dict[str, PatchAssessment] = {}
        self._init_simulated_inventory()

    def _get_approved_baseline(self) -> InstalledVersionInfo:
        appr = settings.patch_baseline.get("approved_versions", {})
        return InstalledVersionInfo(
            os_version=appr.get("os", "Windows 11 Build 22631.4317"),
            firmware_version=appr.get("firmware", "UEFI-v2.9.4"),
            network_driver_version=appr.get("network_driver", "Intel-Wi-Fi-23.40.0.4")
        )

    def _init_simulated_inventory(self):
        approved = self._get_approved_baseline()

        # Simulated device version states
        samples = [
            ("dev-eng-101", InstalledVersionInfo("Windows 11 Build 22621.2000", "UEFI-v2.8.1", "Intel-Wi-Fi-22.10.0.1")),
            ("dev-eng-102", InstalledVersionInfo(approved.os_version, approved.firmware_version, approved.network_driver_version)),
            ("dev-ops-201", InstalledVersionInfo("Windows 11 Build 22631.3000", "UEFI-v2.9.0", "Intel-Wi-Fi-23.40.0.4")),
            ("dev-lab-301", InstalledVersionInfo("Windows 10 Build 19045.3803", "UEFI-v2.7.0", "Intel-Wi-Fi-21.90.0.1")),
            ("real-host-wifi", InstalledVersionInfo(approved.os_version, approved.firmware_version, approved.network_driver_version))
        ]

        for d_id, installed in samples:
            self.assess_device(d_id, installed)

    def assess_device(self, device_id: str, installed: Optional[InstalledVersionInfo] = None) -> PatchAssessment:
        approved = self._get_approved_baseline()
        if installed is None:
            if device_id in self.assessments:
                installed = self.assessments[device_id].installed
            else:
                installed = approved

        diffs = []
        risk_score = 0

        scoring = settings.patch_baseline.get("risk_scoring", {})
        os_weight = int(scoring.get("high_os_outdated_build", 30))
        fw_weight = int(scoring.get("medium_firmware_revision", 20))
        drv_weight = int(scoring.get("critical_driver_major_mismatch", 40))

        # OS diff
        if installed.os_version != approved.os_version:
            diffs.append(f"OS build mismatch: {installed.os_version} (baseline: {approved.os_version})")
            risk_score += os_weight

        # Firmware diff
        if installed.firmware_version != approved.firmware_version:
            diffs.append(f"Firmware mismatch: {installed.firmware_version} (baseline: {approved.firmware_version})")
            risk_score += fw_weight

        # Network Driver diff (Critical for network stability)
        if installed.network_driver_version != approved.network_driver_version:
            diffs.append(f"Network driver mismatch: {installed.network_driver_version} (baseline: {approved.network_driver_version})")
            risk_score += drv_weight

        # Risk classification
        if risk_score >= 50:
            risk_level = PatchRiskLevel.CRITICAL
            status = PatchStatus.OUTDATED
        elif risk_score >= 30:
            risk_level = PatchRiskLevel.HIGH
            status = PatchStatus.OUTDATED
        elif risk_score > 0:
            risk_level = PatchRiskLevel.MEDIUM
            status = PatchStatus.OUTDATED
        else:
            risk_level = PatchRiskLevel.LOW
            status = PatchStatus.COMPLIANT

        assessment = PatchAssessment(
            device_id=device_id,
            installed=installed,
            approved=approved,
            risk_level=risk_level,
            status=status,
            risk_score=risk_score,
            diff_summary=diffs,
            health_score_post_patch=100.0,
            notes="Baseline comparison complete."
        )
        self.assessments[device_id] = assessment
        return assessment

    def schedule_patch(self, device_id: str, maintenance_window: str = "Window-Today-02:00") -> PatchAssessment:
        ass = self.assessments.get(device_id)
        if not ass:
            ass = self.assess_device(device_id)
        ass.status = PatchStatus.SCHEDULED
        ass.scheduled_window = maintenance_window
        ass.notes = f"Scheduled for deployment in maintenance window {maintenance_window}."
        return ass

    def deploy_patch_simulated(self, device_id: str, simulate_health_drop: bool = False) -> PatchAssessment:
        """
        Deploys patch in simulation and immediately runs post-deployment health verification.
        If simulate_health_drop=True (TC-009), health drops to 40% and auto-rollback is initiated!
        """
        ass = self.assessments.get(device_id)
        if not ass:
            ass = self.assess_device(device_id)

        approved = self._get_approved_baseline()
        ass.deployed_at = utcnow()
        ass.status = PatchStatus.HEALTH_VERIFYING

        if simulate_health_drop:
            # Health drops below threshold (e.g. 40% < 70% threshold)
            ass.health_score_post_patch = 40.0
            ass.status = PatchStatus.DEGRADED
            ass.notes = f"Post-patch health dropped to {ass.health_score_post_patch}%. Degradation detected!"

            # INITIATE AUTOMATIC ROLLBACK (FR-PAT-007, TC-009)
            return self.rollback_patch_simulated(device_id, reason="Health degraded post-deployment (score: 40%)")
        else:
            # Healthy deployment
            ass.installed = approved
            ass.health_score_post_patch = 98.5
            ass.status = PatchStatus.VERIFIED_HEALTHY
            ass.risk_level = PatchRiskLevel.LOW
            ass.risk_score = 0
            ass.diff_summary = []
            ass.notes = "Patch deployed and verified healthy (health score: 98.5%)."
            logger.info(f"Patch deployed and verified healthy on {device_id}")
            return ass

    def rollback_patch_simulated(self, device_id: str, reason: str = "Post-deployment health degradation") -> PatchAssessment:
        ass = self.assessments.get(device_id)
        if not ass:
            return None
        ass.rollback_at = utcnow()
        ass.status = PatchStatus.ROLLED_BACK
        ass.notes = f"AUTOMATIC ROLLBACK EXECUTED: {reason}. Host state restored to previous stable version."
        logger.warning(f"Patch rolled back on {device_id}: {reason}")
        return ass

