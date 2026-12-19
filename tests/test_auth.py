import unittest
from fastapi.testclient import TestClient

from app.application.auth_service import auth_service, SESSION_COOKIE_NAME
from app.domain.enums import UserRole
from app.main import app


class TestAuthAndRBAC(unittest.TestCase):

    def test_auth_service_credentials_and_tokens(self):
        # Valid admin credentials
        admin = auth_service.authenticate("admin", "Admin@123")
        self.assertIsNotNone(admin)
        self.assertEqual(admin["role"], UserRole.NOC_ADMIN.value)

        # Valid viewer credentials
        viewer = auth_service.authenticate("operator", "Viewer@123")
        self.assertIsNotNone(viewer)
        self.assertEqual(viewer["role"], UserRole.NOC_VIEWER.value)

        # Invalid password rejected
        self.assertIsNone(auth_service.authenticate("admin", "WrongPass!"))

        # Signed token round-trip & tamper rejection
        tok = auth_service.create_session_token(admin)
        verified = auth_service.verify_session_token(tok)
        self.assertIsNotNone(verified)
        self.assertEqual(verified["username"], "admin")
        self.assertIsNone(auth_service.verify_session_token(tok + "tampered"))

    def test_unauthenticated_redirects_and_401(self):
        client = TestClient(app)

        # Dashboard redirects to /login when unauthenticated
        res_root = client.get("/", follow_redirects=False)
        self.assertEqual(res_root.status_code, 302)
        self.assertEqual(res_root.headers.get("location"), "/login")

        # Login page loads cleanly without exposing credentials
        res_login_page = client.get("/login")
        self.assertEqual(res_login_page.status_code, 200)
        self.assertIn(">\n          Login\n", res_login_page.text)
        self.assertNotIn("Admin@123", res_login_page.text)
        self.assertNotIn("Viewer@123", res_login_page.text)

        # API endpoints reject unauthenticated callers
        res_api = client.get("/api/v1/status")
        self.assertEqual(res_api.status_code, 401)

    def test_viewer_rbac_read_only_enforcement(self):
        client = TestClient(app)

        # Login as NOC_VIEWER
        res_login = client.post("/api/v1/auth/login", json={"username": "operator", "password": "Viewer@123"})
        self.assertEqual(res_login.status_code, 200)
        self.assertIn(SESSION_COOKIE_NAME, res_login.cookies)

        # Read endpoints allowed
        self.assertEqual(client.get("/").status_code, 200)
        self.assertEqual(client.get("/api/v1/status").status_code, 200)
        self.assertEqual(client.get("/api/v1/devices").status_code, 200)

        # Mutating & audit endpoints blocked with 403
        self.assertEqual(client.post("/api/v1/simulate/clear").status_code, 403)
        self.assertEqual(client.post("/api/v1/workflow/multi-node/stage1_outage").status_code, 403)
        self.assertEqual(client.get("/api/v1/auth/audit").status_code, 403)
        self.assertEqual(client.get("/api/v1/documentation/export").status_code, 403)

    def test_admin_full_access_and_logout(self):
        client = TestClient(app)

        # Login failure returns 401
        bad = client.post("/api/v1/auth/login", json={"username": "admin", "password": "bad"})
        self.assertEqual(bad.status_code, 401)

        # Login as NOC_ADMIN
        ok = client.post("/api/v1/auth/login", json={"username": "admin", "password": "Admin@123"})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.json()["user"]["role"], "NOC_ADMIN")

        # Mutating & audit endpoints allowed
        self.assertEqual(client.post("/api/v1/simulate/clear").status_code, 200)
        audit_res = client.get("/api/v1/auth/audit")
        self.assertEqual(audit_res.status_code, 200)
        self.assertGreater(audit_res.json()["total"], 0)

        # Topology & device activation endpoints (live-only mode)
        topo_res = client.get("/api/v1/topology")
        self.assertEqual(topo_res.status_code, 200)
        topo_data = topo_res.json()
        self.assertGreaterEqual(len(topo_data["nodes"]), 1)
        self.assertIn("analytics", topo_data)
        sample_node = topo_data["nodes"][0]
        for field in ("ip_address", "mac_address", "gateway_ip", "dns_server", "asset_code", "overall_state"):
            self.assertIn(field, sample_node)

        pause_res = client.post("/api/v1/devices/real-host-wifi/activate", json={"is_enabled": False})
        self.assertEqual(pause_res.status_code, 200)
        self.assertFalse(pause_res.json()["is_enabled"])

        activate_res = client.post("/api/v1/devices/real-host-wifi/activate", json={"is_enabled": True})
        self.assertEqual(activate_res.status_code, 200)
        self.assertTrue(activate_res.json()["is_enabled"])

        # Logout invalidates session
        out = client.post("/api/v1/auth/logout")
        self.assertEqual(out.status_code, 200)
        self.assertEqual(client.get("/api/v1/status").status_code, 401)

    def test_patch_schedule_rollback_and_workflow_guard(self):
        client = TestClient(app)
        login_res = client.post("/api/v1/auth/login", json={"username": "admin", "password": "Admin@123"})
        self.assertEqual(login_res.status_code, 200)

        # Schedule patch endpoint
        res_sched = client.post(
            "/api/v1/patches/schedule/dev-eng-101",
            json={"maintenance_window": "Window-Test-03:00"},
        )
        self.assertEqual(res_sched.status_code, 200)
        self.assertEqual(res_sched.json()["status"], "SCHEDULED")
        self.assertEqual(res_sched.json()["scheduled_window"], "Window-Test-03:00")

        # Simulated health drop triggers automatic rollback (<70% gate)
        res_drop = client.post(
            "/api/v1/patches/deploy/dev-eng-101",
            json={"simulate_health_drop": True},
        )
        self.assertEqual(res_drop.status_code, 200)
        self.assertEqual(res_drop.json()["status"], "ROLLED_BACK")
        self.assertEqual(res_drop.json()["health_score_post_patch"], 40.0)

        # Documentation export succeeds for NOC_ADMIN
        res_exp = client.get("/api/v1/documentation/export")
        self.assertEqual(res_exp.status_code, 200)
        self.assertIn("PATCH_SCHEDULED", res_exp.text)

        # Multi-node demo workflow cleanly guards live-only mode
        res_wf = client.post("/api/v1/workflow/multi-node/stage1_outage")
        self.assertEqual(res_wf.status_code, 400)
        self.assertIn("include_simulated_fleet", res_wf.json()["detail"])


if __name__ == "__main__":
    unittest.main()

