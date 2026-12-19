import unittest
from datetime import datetime, timezone
from app.domain.enums import (
    FaultStateEnum,
    TriggerType,
    RootCauseScope,
    MonitoringMode,
    DeviceRole
)
from app.domain.models import Device, TriggerEvaluation, DeviceFaultRecord
from app.domain.correlation import TopologyGraph, IncidentCorrelator

class TestIncidentCorrelation(unittest.TestCase):

    def setUp(self):
        self.topo = TopologyGraph()

        # Build topology:
        # VLAN 10 (Engineering): dev1, dev2, dev3
        # VLAN 20 (Operations): dev4, dev5
        self.dev1 = Device(id="dev1", name="Dev-Eng-1", ip_address="10.10.1.10", mac_address="00:11:22:33:44:01", vlan_id=10, mode=MonitoringMode.SIMULATED)
        self.dev2 = Device(id="dev2", name="Dev-Eng-2", ip_address="10.10.1.11", mac_address="00:11:22:33:44:02", vlan_id=10, mode=MonitoringMode.SIMULATED)
        self.dev3 = Device(id="dev3", name="Dev-Eng-3", ip_address="10.10.1.12", mac_address="00:11:22:33:44:03", vlan_id=10, mode=MonitoringMode.SIMULATED)
        self.dev4 = Device(id="dev4", name="Dev-Ops-1", ip_address="10.20.1.10", mac_address="00:11:22:33:44:04", vlan_id=20, mode=MonitoringMode.SIMULATED)
        self.dev5 = Device(id="dev5", name="Dev-Ops-2", ip_address="10.20.1.11", mac_address="00:11:22:33:44:05", vlan_id=20, mode=MonitoringMode.SIMULATED)

        for d in [self.dev1, self.dev2, self.dev3, self.dev4, self.dev5]:
            self.topo.add_device(d)

        self.correlator = IncidentCorrelator(self.topo)

    def _make_eval(self, t_type: TriggerType, state: FaultStateEnum) -> TriggerEvaluation:
        now = datetime.now(timezone.utc)
        return TriggerEvaluation(
            trigger_type=t_type,
            current_state=state,
            consecutive_failures=3 if state == FaultStateEnum.CONFIRMED else 0,
            consecutive_healthy=2 if state == FaultStateEnum.RESOLVED else 0,
            last_evaluated=now,
            last_state_change=now,
        )

    def test_isolated_host_fault_tc002(self):
        # TC-002: Only dev1 on VLAN 10 fails default gateway check, peers dev2 and dev3 are healthy
        records = {
            "dev1": DeviceFaultRecord(
                device_id="dev1",
                triggers={
                    TriggerType.DEFAULT_GATEWAY: self._make_eval(TriggerType.DEFAULT_GATEWAY, FaultStateEnum.CONFIRMED),
                    TriggerType.PHYSICAL_LINK: self._make_eval(TriggerType.PHYSICAL_LINK, FaultStateEnum.HEALTHY),
                },
                overall_state=FaultStateEnum.CONFIRMED
            ),
            "dev2": DeviceFaultRecord(
                device_id="dev2",
                triggers={
                    TriggerType.DEFAULT_GATEWAY: self._make_eval(TriggerType.DEFAULT_GATEWAY, FaultStateEnum.HEALTHY),
                },
                overall_state=FaultStateEnum.HEALTHY
            ),
            "dev3": DeviceFaultRecord(
                device_id="dev3",
                triggers={
                    TriggerType.DEFAULT_GATEWAY: self._make_eval(TriggerType.DEFAULT_GATEWAY, FaultStateEnum.HEALTHY),
                },
                overall_state=FaultStateEnum.HEALTHY
            )
        }

        incidents = self.correlator.correlate(records)
        self.assertEqual(len(incidents), 1)
        inc = incidents[0]
        self.assertEqual(inc.scope, RootCauseScope.HOST)
        self.assertEqual(inc.vlan_id, 10)
        self.assertIn("dev1", inc.affected_device_ids)
        self.assertIn("Isolated host failure", inc.root_cause)

    def test_vlan_wide_failure_tc005(self):
        # TC-005: Multiple devices on VLAN 10 fail simultaneously
        records = {
            "dev1": DeviceFaultRecord(
                device_id="dev1",
                triggers={
                    TriggerType.DEFAULT_GATEWAY: self._make_eval(TriggerType.DEFAULT_GATEWAY, FaultStateEnum.CONFIRMED),
                },
                overall_state=FaultStateEnum.CONFIRMED
            ),
            "dev2": DeviceFaultRecord(
                device_id="dev2",
                triggers={
                    TriggerType.DEFAULT_GATEWAY: self._make_eval(TriggerType.DEFAULT_GATEWAY, FaultStateEnum.CONFIRMED),
                },
                overall_state=FaultStateEnum.CONFIRMED
            ),
            "dev4": DeviceFaultRecord(
                device_id="dev4",
                triggers={
                    TriggerType.DEFAULT_GATEWAY: self._make_eval(TriggerType.DEFAULT_GATEWAY, FaultStateEnum.HEALTHY),
                },
                overall_state=FaultStateEnum.HEALTHY
            )
        }

        incidents = self.correlator.correlate(records)
        self.assertEqual(len(incidents), 1)
        inc = incidents[0]
        self.assertEqual(inc.scope, RootCauseScope.VLAN)
        self.assertEqual(inc.vlan_id, 10)
        self.assertEqual(set(inc.affected_device_ids), {"dev1", "dev2"})
        self.assertIn("VLAN-10 Access Switch or Segment Gateway Failure", inc.root_cause)

    def test_isp_upstream_outage_tc006(self):
        # TC-006: Local links and gateways are healthy, but UPSTREAM_WAN fails across multiple VLANs
        records = {
            "dev1": DeviceFaultRecord(
                device_id="dev1",
                triggers={
                    TriggerType.PHYSICAL_LINK: self._make_eval(TriggerType.PHYSICAL_LINK, FaultStateEnum.HEALTHY),
                    TriggerType.DEFAULT_GATEWAY: self._make_eval(TriggerType.DEFAULT_GATEWAY, FaultStateEnum.HEALTHY),
                    TriggerType.UPSTREAM_WAN: self._make_eval(TriggerType.UPSTREAM_WAN, FaultStateEnum.CONFIRMED),
                },
                overall_state=FaultStateEnum.CONFIRMED
            ),
            "dev4": DeviceFaultRecord(
                device_id="dev4",
                triggers={
                    TriggerType.PHYSICAL_LINK: self._make_eval(TriggerType.PHYSICAL_LINK, FaultStateEnum.HEALTHY),
                    TriggerType.DEFAULT_GATEWAY: self._make_eval(TriggerType.DEFAULT_GATEWAY, FaultStateEnum.HEALTHY),
                    TriggerType.UPSTREAM_WAN: self._make_eval(TriggerType.UPSTREAM_WAN, FaultStateEnum.CONFIRMED),
                },
                overall_state=FaultStateEnum.CONFIRMED
            )
        }

        incidents = self.correlator.correlate(records)
        self.assertEqual(len(incidents), 1)
        inc = incidents[0]
        self.assertEqual(inc.scope, RootCauseScope.ISP_UPSTREAM)
        self.assertIsNone(inc.vlan_id)
        self.assertEqual(set(inc.affected_device_ids), {"dev1", "dev4"})
        self.assertIn("External ISP / Upstream WAN Carrier Outage", inc.root_cause)

if __name__ == "__main__":
    unittest.main()
