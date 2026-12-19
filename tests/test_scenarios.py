import unittest
from app.domain.enums import FaultStateEnum, TriggerType, RootCauseScope, IncidentStatus
from app.application.monitoring_service import MonitoringOrchestrator

class TestEndToEndScenarios(unittest.TestCase):

    def setUp(self):
        self.orchestrator = MonitoringOrchestrator(include_simulated_fleet=True)
        # Suppress real Wi-Fi & persisted LAN probes in unit tests so tests are deterministic and offline-safe
        self.orchestrator.host_collector.collect_all = lambda: {
            t: type('Sample', (), {'is_healthy': True, 'message': 'Mock OK', 'latency_ms': 1.0})()
            for t in TriggerType
        }
        self.orchestrator.lan_monitor.auto_discover_config = {"enabled": False, "interval_seconds": 30}
        self.orchestrator.lan_monitor.collect_all = lambda: {}
        self.orchestrator.alert_service._smtp_config["smtp_enabled"] = False

    def test_tc001_single_host_link_failure_hysteresis(self):
        # TC-001: 3 failed cycles to confirm
        target = "dev-eng-101"
        self.orchestrator.fleet_simulator.inject_fault(
            target_device_id=target,
            trigger_type=TriggerType.PHYSICAL_LINK,
            cycles=5,
            message="Link flap down"
        )

        # Cycle 1: Suspect
        res1 = self.orchestrator.run_monitoring_cycle()
        rec = self.orchestrator.fault_records[target]
        self.assertEqual(rec.triggers[TriggerType.PHYSICAL_LINK].current_state, FaultStateEnum.SUSPECT)
        self.assertEqual(len(self.orchestrator.active_incidents), 0)

        # Cycle 2: Suspect
        res2 = self.orchestrator.run_monitoring_cycle()
        rec = self.orchestrator.fault_records[target]
        self.assertEqual(rec.triggers[TriggerType.PHYSICAL_LINK].current_state, FaultStateEnum.SUSPECT)
        self.assertEqual(len(self.orchestrator.active_incidents), 0)

        # Cycle 3: CONFIRMED!
        res3 = self.orchestrator.run_monitoring_cycle()
        rec = self.orchestrator.fault_records[target]
        self.assertEqual(rec.triggers[TriggerType.PHYSICAL_LINK].current_state, FaultStateEnum.CONFIRMED)
        self.assertEqual(len(self.orchestrator.active_incidents), 1)

    def test_tc005_vlan_wide_failure(self):
        # TC-005: Multiple devices on VLAN 10 fail gateway check
        self.orchestrator.fleet_simulator.inject_fault(
            target_vlan_id=10,
            trigger_type=TriggerType.DEFAULT_GATEWAY,
            cycles=5,
            message="Switch 10 trunk down"
        )

        for _ in range(3):
            self.orchestrator.run_monitoring_cycle()

        self.assertEqual(len(self.orchestrator.active_incidents), 1)
        inc = list(self.orchestrator.active_incidents.values())[0]
        self.assertEqual(inc.scope, RootCauseScope.VLAN)
        self.assertEqual(inc.vlan_id, 10)
        self.assertGreaterEqual(len(inc.affected_device_ids), 2)

    def test_tc006_upstream_isp_outage(self):
        # TC-006: WAN unreachable across VLAN 10 and VLAN 20
        self.orchestrator.fleet_simulator.inject_fault(
            target_device_id="dev-eng-101",
            trigger_type=TriggerType.UPSTREAM_WAN,
            cycles=5
        )
        self.orchestrator.fleet_simulator.inject_fault(
            target_device_id="dev-ops-201",
            trigger_type=TriggerType.UPSTREAM_WAN,
            cycles=5
        )

        for _ in range(3):
            self.orchestrator.run_monitoring_cycle()

        self.assertEqual(len(self.orchestrator.active_incidents), 1)
        inc = list(self.orchestrator.active_incidents.values())[0]
        self.assertEqual(inc.scope, RootCauseScope.ISP_UPSTREAM)

    def test_tc010_concurrent_recovery_and_async_alert(self):
        # TC-010: Incident generates recovery attempt and alert record without blocking
        target = "dev-eng-102"
        self.orchestrator.fleet_simulator.inject_fault(
            target_device_id=target,
            trigger_type=TriggerType.DNS_RESOLUTION,
            cycles=5
        )

        for _ in range(3):
            self.orchestrator.run_monitoring_cycle()

        self.assertGreaterEqual(len(self.orchestrator.recovery_service.history), 1)
        self.assertGreaterEqual(len(self.orchestrator.alert_service.alerts), 1)

    def test_five_system_outage_stage_by_stage_self_healing_and_closure(self):
        # 5 systems across VLAN 10 and VLAN 20 fail UPSTREAM_WAN with auto_heal=True
        target_systems = ["dev-eng-101", "dev-eng-102", "dev-eng-103", "dev-ops-201", "dev-ops-202"]
        self.orchestrator.auto_recovery_enabled = False

        for d_id in target_systems:
            self.orchestrator.fleet_simulator.inject_fault(
                target_device_id=d_id,
                trigger_type=TriggerType.UPSTREAM_WAN,
                cycles=20,
                message="5-system WAN carrier outage",
                auto_heal=True
            )

        # Stage 1: 3 cycles -> CONFIRMED + OPEN incident + Alert
        for _ in range(3):
            self.orchestrator.run_monitoring_cycle()

        self.assertEqual(len(self.orchestrator.active_incidents), 1)
        inc = list(self.orchestrator.active_incidents.values())[0]
        self.assertEqual(inc.status, IncidentStatus.OPEN)
        self.assertEqual(inc.scope, RootCauseScope.ISP_UPSTREAM)
        self.assertEqual(set(inc.affected_device_ids), set(target_systems))
        self.assertEqual(len(self.orchestrator.alert_service.alerts), 1)

        # Stage 3: Execute automated self-healing -> clears auto_heal faults
        self.orchestrator.auto_recovery_enabled = True
        attempts = self.orchestrator.trigger_recovery_for_active_incidents()
        self.assertEqual(len(attempts), 5)
        self.assertEqual(len(self.orchestrator.fleet_simulator.active_injections), 0)

        # Stage 4: 2 healthy cycles -> RESOLVED & incident closed, 3rd -> HEALTHY
        self.orchestrator.run_monitoring_cycle()
        self.assertEqual(len(self.orchestrator.active_incidents), 1)
        self.orchestrator.run_monitoring_cycle()
        self.assertEqual(len(self.orchestrator.active_incidents), 0)
        self.assertEqual(len(self.orchestrator.resolved_incidents), 1)
        self.assertEqual(self.orchestrator.resolved_incidents[0].status, IncidentStatus.RESOLVED)
        self.assertIsNotNone(self.orchestrator.resolved_incidents[0].resolved_at)

        self.orchestrator.run_monitoring_cycle()
        for d_id in target_systems:
            self.assertEqual(self.orchestrator.fault_records[d_id].overall_state, FaultStateEnum.HEALTHY)

if __name__ == "__main__":
    unittest.main()

