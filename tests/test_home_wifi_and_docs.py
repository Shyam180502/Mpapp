import unittest
from unittest.mock import patch
from sqlalchemy import text
from fastapi.testclient import TestClient

from app.main import app
from app.core.config import settings
from app.domain.enums import TriggerType, FaultStateEnum, IncidentStatus
from app.domain.models import TelemetrySample
from app.infrastructure.persistence.database import engine, init_db
from app.application.monitoring_service import MonitoringOrchestrator
from app.application.documentation_service import documentation_service


def _healthy_host_samples(dev_id="real-host-wifi"):
    return {
        t: TelemetrySample(device_id=dev_id, trigger_type=t, is_healthy=True, latency_ms=2.0, message="Mock healthy")
        for t in TriggerType
    }


def _lan_samples_for(dev_id: str, is_up: bool):
    msg = "Mock LAN ICMP reachable" if is_up else "Mock LAN ICMP unreachable"
    return {
        TriggerType.PHYSICAL_LINK: TelemetrySample(dev_id, TriggerType.PHYSICAL_LINK, is_up, 2.0, msg),
        TriggerType.DEFAULT_GATEWAY: TelemetrySample(dev_id, TriggerType.DEFAULT_GATEWAY, is_up, 2.0, msg),
        TriggerType.DNS_RESOLUTION: TelemetrySample(dev_id, TriggerType.DNS_RESOLUTION, True, 2.0, "Gateway DNS OK"),
        TriggerType.DHCP_LEASE: TelemetrySample(dev_id, TriggerType.DHCP_LEASE, True, 0.0, "Static LAN IP"),
        TriggerType.UPSTREAM_WAN: TelemetrySample(dev_id, TriggerType.UPSTREAM_WAN, True, 0.0, "Inherited"),
    }


class TestHomeWifiAndDocumentation(unittest.TestCase):

    def test_live_only_mode_excludes_hardcoded_simulated_devices(self):
        orch = MonitoringOrchestrator()
        self.assertFalse(orch.include_simulated_fleet)
        self.assertIn("real-host-wifi", orch.devices)
        for sim_id in ("dev-eng-101", "gw-vlan-20", "isp-router-01"):
            self.assertNotIn(sim_id, orch.devices)

    def test_sqlite_incidents_columns_migrated(self):
        init_db()
        with engine.connect() as conn:
            cols = {row[1] for row in conn.execute(text("PRAGMA table_info(incidents)")).fetchall()}
        self.assertIn("assigned_to", cols)
        self.assertIn("assigned_email", cols)
        self.assertIn("resolution_notes", cols)

    def test_real_lan_auto_resolve_and_documentation(self):
        orch = MonitoringOrchestrator()
        orch.host_collector.collect_all = lambda: _healthy_host_samples(orch.host_collector.device_id)
        orch.recovery_service._execute_real_safe_remediation = (
            lambda **kw: (f"Mock healed {kw.get('target_ip')}", False)
        )

        dev = orch.add_real_lan_device(
            name="Test Home Phone",
            ip_address="192.168.1.241",
            mac_address="AA:BB:CC:DD:EE:41",
            role="HOST",
        )
        try:
            self.assertIn(dev.id, orch.devices)
            # 1. Simulate device offline for 3 cycles -> CONFIRMED + OPEN Incident
            orch.lan_monitor.collect_all = lambda: {dev.id: _lan_samples_for(dev.id, False)}
            orch.auto_recovery_enabled = False
            for _ in range(3):
                orch.run_monitoring_cycle()

            self.assertEqual(orch.fault_records[dev.id].overall_state, FaultStateEnum.CONFIRMED)
            self.assertEqual(len(orch.active_incidents), 1)
            inc = list(orch.active_incidents.values())[0]
            self.assertEqual(inc.status, IncidentStatus.OPEN)

            # 2. Trigger recovery (solvable) and device returns UP across healthy_to_resolve cycles
            orch.trigger_recovery_for_active_incidents()
            orch.lan_monitor.collect_all = lambda: {dev.id: _lan_samples_for(dev.id, True)}
            orch.run_monitoring_cycle()
            orch.run_monitoring_cycle()

            self.assertEqual(len(orch.active_incidents), 0)
            self.assertTrue(any(r.id == inc.id and r.status == IncidentStatus.RESOLVED for r in orch.resolved_incidents))

            logs = documentation_service.get_logs(incident_id=inc.id, limit=50)
            action_types = {l["action_type"] for l in logs}
            self.assertIn("INCIDENT_CREATED", action_types)
            self.assertIn("RECOVERY_ATTEMPT", action_types)
            self.assertIn("INCIDENT_RESOLVED", action_types)
        finally:
            orch.remove_real_lan_device(dev.id)

    def test_unsolvable_real_lan_escalates_and_assigns_oncall(self):
        orch = MonitoringOrchestrator()
        orch.host_collector.collect_all = lambda: _healthy_host_samples(orch.host_collector.device_id)
        orch.recovery_service._execute_real_safe_remediation = (
            lambda **kw: (f"{kw.get('target_ip')} still unreachable", False)
        )

        prev_smtp = orch.alert_service.get_smtp_config(mask_password=False)
        orch.alert_service.update_smtp_config({
            "smtp_enabled": False,
            "oncall_name": "Test On-Call Engineer",
            "oncall_email": "oncall.test@gmail.com",
        })

        dev = orch.add_real_lan_device(
            name="Unreachable Router",
            ip_address="192.168.1.242",
            mac_address="AA:BB:CC:DD:EE:42",
            role="GATEWAY",
        )
        try:
            with patch.dict(settings.recovery_policies["PHYSICAL_LINK"], {"cooldown_seconds": 0, "max_retries": 2}):
                orch.lan_monitor.collect_all = lambda: {dev.id: _lan_samples_for(dev.id, False)}
                orch.auto_recovery_enabled = True
                # 3 cycles to confirm + attempt 1; +2 more cycles to exhaust max_retries=2 -> ESCALATED
                for _ in range(6):
                    orch.run_monitoring_cycle()

            self.assertEqual(len(orch.active_incidents), 1)
            inc = list(orch.active_incidents.values())[0]
            self.assertEqual(inc.status, IncidentStatus.ESCALATED)
            self.assertEqual(inc.assigned_to, "Test On-Call Engineer")
            self.assertEqual(inc.assigned_email, "oncall.test@gmail.com")

            logs = documentation_service.get_logs(incident_id=inc.id, limit=50)
            action_types = {l["action_type"] for l in logs}
            self.assertIn("INCIDENT_ESCALATED", action_types)
            self.assertIn("EMAIL_DISPATCHED", action_types)

            md = documentation_service.export_markdown(incident_id=inc.id)
            self.assertIn("INCIDENT_ESCALATED", md)
            self.assertIn("Test On-Call Engineer", md)
        finally:
            orch.remove_real_lan_device(dev.id)
            orch.alert_service.update_smtp_config(prev_smtp)

    def test_api_rbac_for_smtp_lan_and_documentation(self):
        with TestClient(app) as client:
            # Login as viewer
            r_view = client.post("/api/v1/auth/login", json={"username": "operator", "password": "Viewer@123"})
            self.assertEqual(r_view.status_code, 200)
            self.assertEqual(client.get("/api/v1/config/smtp").status_code, 403)
            self.assertEqual(
                client.post("/api/v1/lan/devices", json={"name": "Blocked", "ip_address": "192.168.1.249"}).status_code,
                403,
            )

            # Login as admin
            r_adm = client.post("/api/v1/auth/login", json={"username": "admin", "password": "Admin@123"})
            self.assertEqual(r_adm.status_code, 200)
            smtp_res = client.get("/api/v1/config/smtp")
            self.assertEqual(smtp_res.status_code, 200)
            smtp_body = smtp_res.json()
            self.assertEqual(smtp_body["smtp_host"], "smtp.gmail.com")

            docs_res = client.get("/api/v1/documentation/actions?page=1&page_size=5")
            self.assertEqual(docs_res.status_code, 200)
            self.assertIn("items", docs_res.json())

            exp_res = client.get("/api/v1/documentation/export")
            self.assertEqual(exp_res.status_code, 200)
            self.assertIn("# Complete System Action Documentation Report", exp_res.text)

            # Viewer cannot toggle auto-discover
            client.post("/api/v1/auth/login", json={"username": "operator", "password": "Viewer@123"})
            self.assertEqual(
                client.post("/api/v1/lan/auto-discover", json={"enabled": True, "run_now": False}).status_code,
                403,
            )

            # Admin can read and toggle auto-discover (without running live scan)
            client.post("/api/v1/auth/login", json={"username": "admin", "password": "Admin@123"})
            prev_auto = client.get("/api/v1/lan/auto-discover").json()
            try:
                tog = client.post("/api/v1/lan/auto-discover", json={"enabled": True, "interval_seconds": 30, "run_now": False})
                self.assertEqual(tog.status_code, 200)
                self.assertTrue(tog.json()["enabled"])
            finally:
                client.post(
                    "/api/v1/lan/auto-discover",
                    json={"enabled": prev_auto.get("enabled", False), "interval_seconds": prev_auto.get("interval_seconds", 30), "run_now": False},
                )

            # Verify test email raises ValueError when Gmail or Brevo credentials are missing
            from app.application.alert_service import AlertService
            svc = AlertService()
            svc._smtp_config["delivery_mode"] = "GMAIL_SMTP"
            svc._smtp_config["smtp_user"] = ""
            svc._smtp_config["smtp_password"] = ""
            with self.assertRaises(ValueError):
                svc.send_test_email("recipient@gmail.com")

            svc._smtp_config["delivery_mode"] = "BREVO_API"
            svc._smtp_config["brevo_api_key"] = ""
            with self.assertRaises(ValueError):
                svc.send_test_email("recipient@gmail.com")

            # Verify Brevo masking and mocked HTTPS delivery (status 201 -> SENT_BREVO)
            svc._smtp_config["sender_email"] = "sender@gmail.com"
            svc._smtp_config["brevo_api_key"] = "xkeysib-secret-test-key"
            masked = svc.get_smtp_config(mask_password=True)
            self.assertTrue(masked["brevo_api_key_configured"])
            self.assertEqual(masked["brevo_api_key"], "••••••••••••")

            class _FakeResp:
                status = 201
                def read(self):
                    return b'{"messageId":"<msg-123>"}'
                def __enter__(self):
                    return self
                def __exit__(self, *args):
                    return False

            with patch("urllib.request.urlopen", return_value=_FakeResp()):
                res = svc.send_test_email("recipient@gmail.com")
                self.assertEqual(res.delivery_status, "SENT_BREVO")

            # Verify Google Apps Script URL masking, validation, success, and permission HTML detection
            svc._smtp_config["delivery_mode"] = "GOOGLE_APPS_SCRIPT"
            svc._smtp_config["apps_script_url"] = ""
            with self.assertRaises(ValueError):
                svc.send_test_email("recipient@gmail.com")

            svc._smtp_config["apps_script_url"] = "https://script.google.com/macros/s/FAKEID123/exec"
            masked2 = svc.get_smtp_config(mask_password=True)
            self.assertTrue(masked2["apps_script_url_configured"])
            self.assertEqual(masked2["apps_script_url"], "••••••••••••")

            class _FakeAppsOk:
                status = 200
                def read(self):
                    return b'{"ok":true}'
                def __enter__(self):
                    return self
                def __exit__(self, *args):
                    return False

            with patch("urllib.request.urlopen", return_value=_FakeAppsOk()):
                res_ok = svc.send_test_email("recipient@gmail.com")
                self.assertEqual(res_ok.delivery_status, "SENT_APPS_SCRIPT")

            class _FakeAppsLoginHtml:
                status = 200
                def read(self):
                    return b'<!doctype html><html><script>accounts.google.com</script></html>'
                def __enter__(self):
                    return self
                def __exit__(self, *args):
                    return False

            with patch("urllib.request.urlopen", return_value=_FakeAppsLoginHtml()):
                res_perm = svc.send_test_email("recipient@gmail.com")
                self.assertEqual(res_perm.delivery_status, "APPS_SCRIPT_FAILED")
                self.assertIn("Who has access: Anyone", res_perm.error)

    def test_auto_discovery_and_dhcp_mac_ip_sync(self):
        orch = MonitoringOrchestrator()
        orch.host_collector.collect_all = lambda: _healthy_host_samples(orch.host_collector.device_id)
        # 1. Verify real host sync updates IP/MAC dynamically when network changes
        host_dev = orch.devices[orch.host_collector.device_id]
        orch.host_collector._detect_host_interface = lambda: ("Wi-Fi-New", "192.168.50.10", "AA:11:22:33:44:55")
        changed = orch.host_collector.sync_device_info(host_dev)
        self.assertTrue(changed)
        self.assertEqual(host_dev.ip_address, "192.168.50.10")
        self.assertEqual(host_dev.mac_address, "AA:11:22:33:44:55")

        # 2. Verify new LAN neighbor is auto-added, then DHCP IP change for same MAC updates existing device
        orch.lan_monitor.discover_arp_neighbors = lambda: [
            {"ip_address": "192.168.50.20", "mac_address": "CC:DD:EE:FF:00:20", "hostname": "Pixel-Phone", "role": "HOST", "is_gateway": False}
        ]
        res1 = orch.sync_lan_devices_auto(use_full_scan=False)
        self.assertEqual(len(res1["added"]), 1)
        dev_id = res1["added"][0]
        try:
            self.assertIn(dev_id, orch.devices)
            self.assertEqual(orch.devices[dev_id].ip_address, "192.168.50.20")

            # Simulate DHCP assigning a new IP to the same MAC
            orch.lan_monitor.discover_arp_neighbors = lambda: [
                {"ip_address": "192.168.50.99", "mac_address": "CC:DD:EE:FF:00:20", "hostname": "Pixel-Phone", "role": "HOST", "is_gateway": False}
            ]
            res2 = orch.sync_lan_devices_auto(use_full_scan=False)
            self.assertEqual(res2["added"], [])
            self.assertEqual(res2["updated"], [dev_id])
            self.assertEqual(orch.devices[dev_id].ip_address, "192.168.50.99")

            # 3. Verify renaming updates name persistently and downtime alert includes rich device details
            renamed = orch.rename_device(dev_id, "Shyam Living Room Phone")
            self.assertEqual(renamed.name, "Shyam Living Room Phone")
            self.assertEqual(orch.topology.devices[dev_id].name, "Shyam Living Room Phone")

            orch.auto_recovery_enabled = False
            orch.lan_monitor.collect_all = lambda: {dev_id: _lan_samples_for(dev_id, False)}
            for _ in range(3):
                orch.run_monitoring_cycle()

            self.assertGreaterEqual(len(orch.alert_service.alerts), 1)
            latest_alert = orch.alert_service.alerts[-1]
            self.assertIn("Shyam Living Room Phone", latest_alert.subject)
            self.assertIn("192.168.50.99", latest_alert.body)
            self.assertIn("CC:DD:EE:FF:00:20", latest_alert.body)
        finally:
            orch.remove_real_lan_device(dev_id)

    def test_device_rename_api_rbac(self):
        with TestClient(app) as client:
            # Register temporary LAN device as admin
            client.post("/api/v1/auth/login", json={"username": "admin", "password": "Admin@123"})
            reg = client.post("/api/v1/lan/devices", json={"name": "Temp-Cam", "ip_address": "192.168.1.243"})
            self.assertEqual(reg.status_code, 200)
            dev_id = reg.json()["device"]["id"]
            try:
                # Viewer blocked
                client.post("/api/v1/auth/login", json={"username": "operator", "password": "Viewer@123"})
                self.assertEqual(client.patch(f"/api/v1/lan/devices/{dev_id}", json={"name": "Hack"}).status_code, 403)

                # Admin can rename via PATCH and topology reflects custom_name
                client.post("/api/v1/auth/login", json={"username": "admin", "password": "Admin@123"})
                ren = client.patch(f"/api/v1/lan/devices/{dev_id}", json={"name": "Front Door Camera"})
                self.assertEqual(ren.status_code, 200)
                self.assertEqual(ren.json()["device"]["name"], "Front Door Camera")

                topo = client.get("/api/v1/topology").json()
                node = next(n for n in topo["nodes"] if n["id"] == dev_id)
                self.assertEqual(node["name"], "Front Door Camera")
                self.assertTrue(node["custom_name"])
            finally:
                client.post("/api/v1/auth/login", json={"username": "admin", "password": "Admin@123"})
                client.delete(f"/api/v1/lan/devices/{dev_id}")


if __name__ == "__main__":
    unittest.main()
