import unittest
import asyncio
from app.api.v1.endpoints import (
    get_system_status,
    get_devices,
    get_incidents,
    get_patch_assessments,
    get_recovery_history,
    get_alerts,
    get_telemetry_logs,
    get_theme_config,
    update_theme_config,
    clear_faults,
    ThemeConfigRequest,
    orchestrator
)
from app.domain.enums import TriggerType

class TestAPIEndpoints(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        # Opt endpoints.orchestrator into simulated multi-VLAN devices for pagination/filter unit checks
        cls._prev_sim = orchestrator.include_simulated_fleet
        if not orchestrator.include_simulated_fleet:
            orchestrator.include_simulated_fleet = True
            for d_id, dev in orchestrator.fleet_simulator.devices.items():
                orchestrator.devices[d_id] = dev
                orchestrator.topology.add_device(dev)
                if d_id not in orchestrator.fault_records:
                    from app.domain.models import DeviceFaultRecord
                    rec = DeviceFaultRecord(device_id=d_id)
                    for t_type in TriggerType:
                        rec.triggers[t_type] = orchestrator.state_machine.create_initial_evaluation(t_type)
                    orchestrator.fault_records[d_id] = rec

    @classmethod
    def tearDownClass(cls):
        if not cls._prev_sim:
            orchestrator.include_simulated_fleet = False
            for d_id in list(orchestrator.fleet_simulator.devices.keys()):
                orchestrator.devices.pop(d_id, None)
                orchestrator.topology.devices.pop(d_id, None)
                orchestrator.fault_records.pop(d_id, None)
            orchestrator._rebuild_live_links()

    def test_get_status(self):
        data = get_system_status()
        self.assertEqual(data["status"], "OPERATIONAL")
        self.assertIn("total_devices", data)
        self.assertIn("healthy_devices", data)
        self.assertIn("patch_compliance_pct", data)

    def test_get_devices_server_side_pagination(self):
        # Test server-side pagination with page=1, page_size=3
        res = get_devices(page=1, page_size=3)
        self.assertIn("items", res)
        self.assertIn("total", res)
        self.assertIn("page", res)
        self.assertIn("page_size", res)
        self.assertIn("total_pages", res)
        self.assertIn("has_next", res)

        self.assertEqual(res["page"], 1)
        self.assertEqual(res["page_size"], 3)
        self.assertLessEqual(len(res["items"]), 3)
        self.assertTrue(res["has_next"])

        # Check item structure
        dev = res["items"][0]
        self.assertIn("id", dev)
        self.assertIn("name", dev)
        self.assertIn("ip_address", dev)
        self.assertIn("overall_state", dev)
        self.assertIn("triggers", dev)

    def test_get_devices_server_side_search_filter(self):
        # Search for specific device
        res = get_devices(search="dev-eng-101")
        self.assertEqual(res["total"], 1)
        self.assertEqual(res["items"][0]["id"], "dev-eng-101")

        # Filter by VLAN 20
        res_vlan = get_devices(vlan_id=20)
        for d in res_vlan["items"]:
            self.assertEqual(d["vlan_id"], 20)

    def test_get_incidents_pagination(self):
        res = get_incidents(page=1, page_size=5)
        self.assertIn("items", res)
        self.assertIn("total", res)
        self.assertIn("active_count", res)

    def test_get_patches_pagination(self):
        res = get_patch_assessments(page=1, page_size=4)
        self.assertIn("items", res)
        self.assertIn("total", res)
        self.assertLessEqual(len(res["items"]), 4)
        if res["items"]:
            p = res["items"][0]
            self.assertIn("device_id", p)
            self.assertIn("risk_level", p)
            self.assertIn("installed", p)

    def test_get_recovery_history_pagination(self):
        res = get_recovery_history(page=1, page_size=5)
        self.assertIn("items", res)
        self.assertIn("total", res)

    def test_get_alerts_pagination(self):
        res = get_alerts(page=1, page_size=5)
        self.assertIn("items", res)
        self.assertIn("total", res)

    def test_get_telemetry_logs_pagination(self):
        # Run one cycle to ensure telemetry history has samples
        orchestrator.run_monitoring_cycle()
        res = get_telemetry_logs(page=1, page_size=10)
        self.assertIn("items", res)
        self.assertIn("total", res)
        self.assertGreater(res["total"], 0)
        sample = res["items"][0]
        self.assertIn("device_id", sample)
        self.assertIn("trigger_type", sample)
        self.assertIn("is_healthy", sample)

    def test_theme_configuration_get_and_update(self):
        # 1. Get default theme
        theme = get_theme_config()
        self.assertIn("primary_color", theme)
        self.assertIn("card_color", theme)

        # 2. Update theme (Emerald Green)
        req = ThemeConfigRequest(
            preset_name="Emerald Ops Test",
            primary_color="#10B981",
            card_color="#11221B"
        )
        updated = update_theme_config(req)
        self.assertEqual(updated["primary_color"], "#10B981")
        self.assertEqual(updated["card_color"], "#11221B")

        # 3. Verify persistence
        re_fetched = get_theme_config()
        self.assertEqual(re_fetched["primary_color"], "#10B981")

    def test_clear_faults(self):
        res = clear_faults()
        self.assertEqual(res["status"], "INJECTIONS_CLEARED")

if __name__ == "__main__":
    unittest.main()
