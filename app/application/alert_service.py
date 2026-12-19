import asyncio
import json
import os
import smtplib
import ssl
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import Any, Dict, List, Optional

from app.core.config import settings
from app.core.logging import logger
from app.domain.models import AlertRecord, Incident
from app.infrastructure.persistence.database import SessionLocal, init_db
from app.infrastructure.persistence.models import SystemConfigEntity


def utcnow():
    return datetime.now(timezone.utc)


class AlertService:
    """
    Alerting & Escalation Engine (FR-ALT-001 to FR-ALT-004):
    - Dispatches alerts without delaying recovery execution.
    - Assigns unsolvable (ESCALATED) incidents to the configured On-Call Engineer.
    - Sends real Gmail/SMTP STARTTLS emails when enabled, with graceful local logging fallback.
    - Persists SMTP & On-Call configuration in SQLite (`system_configs`).
    """

    SMTP_CONFIG_KEY = "smtp_config"

    def __init__(self):
        init_db()
        self.alerts: List[AlertRecord] = []
        self._smtp_config: Dict[str, Any] = self._load_smtp_config()

    def _default_smtp_config(self) -> Dict[str, Any]:
        cfg = settings.alerting or {}
        engineers = cfg.get("on_call_engineers", [])
        primary = engineers[0] if engineers else {
            "name": "R. Shyamkumar (Primary On-Call)",
            "email": "shyamkumar.bits@campus-network.org",
            "role": "PRIMARY",
        }
        return {
            "smtp_enabled": bool(os.getenv("NOC_SMTP_USER") and os.getenv("NOC_SMTP_PASSWORD")) or bool(os.getenv("NOC_BREVO_API_KEY")) or bool(cfg.get("smtp_enabled", False)),
            "delivery_mode": os.getenv("NOC_DELIVERY_MODE", cfg.get("delivery_mode", "BREVO_API" if os.getenv("NOC_BREVO_API_KEY") else "GOOGLE_APPS_SCRIPT")),
            "smtp_host": os.getenv("NOC_SMTP_HOST", cfg.get("smtp_host", "smtp.gmail.com")),
            "smtp_port": int(os.getenv("NOC_SMTP_PORT", cfg.get("smtp_port", 587))),
            "smtp_use_tls": bool(cfg.get("smtp_use_tls", True)),
            "smtp_user": os.getenv("NOC_SMTP_USER", cfg.get("smtp_user", "")),
            "smtp_password": os.getenv("NOC_SMTP_PASSWORD", cfg.get("smtp_password", "")),
            "brevo_api_key": os.getenv("NOC_BREVO_API_KEY", cfg.get("brevo_api_key", "")),
            "apps_script_url": os.getenv("NOC_APPS_SCRIPT_URL", cfg.get("apps_script_url", "")),
            "sender_email": os.getenv("NOC_SENDER_EMAIL", cfg.get("sender_email", "")),
            "oncall_name": os.getenv("NOC_ONCALL_NAME", primary.get("name", "Primary On-Call Engineer")),
            "oncall_email": os.getenv("NOC_ONCALL_EMAIL", primary.get("email", "")),
        }

    def _load_smtp_config(self) -> Dict[str, Any]:
        base = self._default_smtp_config()
        session = SessionLocal()
        try:
            entity = session.query(SystemConfigEntity).filter_by(key=self.SMTP_CONFIG_KEY).first()
            if entity and isinstance(entity.value_json, dict):
                merged = {**base, **entity.value_json}
                # Env vars take precedence if explicitly provided
                if os.getenv("NOC_SMTP_USER"):
                    merged["smtp_user"] = os.getenv("NOC_SMTP_USER")
                if os.getenv("NOC_SMTP_PASSWORD"):
                    merged["smtp_password"] = os.getenv("NOC_SMTP_PASSWORD")
                return merged
            return base
        except Exception:
            return base
        finally:
            session.close()

    def get_smtp_config(self, mask_password: bool = True) -> Dict[str, Any]:
        cfg = dict(self._smtp_config)
        if mask_password:
            pw = cfg.get("smtp_password") or ""
            has_pw = bool(pw)
            has_brevo = bool(cfg.get("brevo_api_key"))
            has_apps_script = bool(cfg.get("apps_script_url"))
            cfg["smtp_password_configured"] = has_pw
            cfg["smtp_app_password_valid"] = (len(pw) == 16)
            cfg["smtp_password"] = "••••••••••••" if has_pw else ""
            cfg["brevo_api_key_configured"] = has_brevo
            cfg["brevo_api_key"] = "••••••••••••" if has_brevo else ""
            cfg["apps_script_url_configured"] = has_apps_script
            cfg["apps_script_url"] = "••••••••••••" if has_apps_script else ""
        return cfg

    def update_smtp_config(self, updates: Dict[str, Any]) -> Dict[str, Any]:
        clean = dict(self._smtp_config)
        for k, v in updates.items():
            if k == "smtp_password":
                stripped = "".join(str(v or "").split())
                if not stripped or stripped == "••••••••••••":
                    continue
                clean[k] = stripped
                continue
            if k in ("brevo_api_key", "apps_script_url"):
                stripped_val = str(v or "").strip()
                if not stripped_val or stripped_val == "••••••••••••":
                    continue
                clean[k] = stripped_val
                continue
            if v is not None:
                clean[k] = v.strip() if isinstance(v, str) else v

        session = SessionLocal()
        try:
            entity = session.query(SystemConfigEntity).filter_by(key=self.SMTP_CONFIG_KEY).first()
            if not entity:
                session.add(SystemConfigEntity(key=self.SMTP_CONFIG_KEY, value_json=clean))
            else:
                entity.value_json = clean
            session.commit()
            self._smtp_config = clean
        except Exception as e:
            session.rollback()
            logger.error(f"Failed saving SMTP configuration: {e}")
            self._smtp_config = clean
        finally:
            session.close()
        return self.get_smtp_config(mask_password=True)

    def assign_on_call_engineer(self, incident: Incident) -> Dict[str, str]:
        name = self._smtp_config.get("oncall_name") or "Primary On-Call Engineer"
        email = (self._smtp_config.get("oncall_email") or "").strip()
        if not email:
            recipients = settings.alerting.get("on_call_recipients", ["noc-oncall@campus-network.org"])
            email = recipients[0] if recipients else "noc-oncall@campus-network.org"

        incident.assigned_to = name
        incident.assigned_email = email
        return {"name": name, "email": email}

    def _get_target_recipients(self, incident: Optional[Incident] = None, is_escalation: bool = False) -> List[str]:
        targets: List[str] = []
        if incident and incident.assigned_email:
            targets.append(incident.assigned_email)
        oncall_email = (self._smtp_config.get("oncall_email") or "").strip()
        if oncall_email and oncall_email not in targets:
            targets.append(oncall_email)
        if not targets:
            for r in settings.alerting.get("on_call_recipients", ["noc-oncall@campus-network.org"]):
                if r not in targets:
                    targets.append(r)
        return targets

    @staticmethod
    def _format_device_details_block(device_details: Optional[List[Dict[str, Any]]]) -> str:
        if not device_details:
            return ""
        lines = ["\nAffected Device Details:"]
        for d in device_details:
            lines.append(
                f"  - Name: {d.get('name', d.get('id', 'Unknown'))} | "
                f"IP: {d.get('ip_address', '-')} | "
                f"MAC: {d.get('mac_address', '-')} | "
                f"Role: {d.get('role', '-')} ({d.get('mode', '-')}) | "
                f"State: {d.get('state', 'DOWN')} | "
                f"Detail: {d.get('detail', '-')}"
            )
        return "\n".join(lines) + "\n"

    def send_incident_alert(
        self,
        incident: Incident,
        is_escalation: bool = False,
        device_details: Optional[List[Dict[str, Any]]] = None,
    ) -> AlertRecord:
        """
        Dispatches an incident alert or escalation email (assigning on-call engineer on escalation).
        """
        alert_id = f"ALT-{uuid.uuid4().hex[:8].upper()}"

        if is_escalation:
            engineer = self.assign_on_call_engineer(incident)
            prefix = f"[ESCALATION - ASSIGNED TO {engineer['name'].upper()}]"
            assigned_line = f"Assigned On-Call Engineer: {engineer['name']} <{engineer['email']}>\n"
        else:
            prefix = "[INCIDENT ALERT]"
            oncall_name = self._smtp_config.get("oncall_name") or "On-Call Engineer"
            oncall_email = (self._smtp_config.get("oncall_email") or "").strip()
            assigned_line = f"Notified On-Call Engineer: {oncall_name} <{oncall_email}>\n" if oncall_email else ""

        recipients_list = self._get_target_recipients(incident, is_escalation=is_escalation)
        recipient_str = ", ".join(recipients_list)

        dev_label = ""
        if device_details:
            names = [f"{d.get('name', d.get('id'))} ({d.get('ip_address', '-')})" for d in device_details[:3]]
            if len(device_details) > 3:
                names.append(f"+{len(device_details) - 3} more")
            dev_label = " [" + ", ".join(names) + "]"

        subject = f"{prefix} {incident.scope.value} Failure{dev_label}: {incident.root_cause}"
        details_block = self._format_device_details_block(device_details)

        body = (
            f"Incident ID: {incident.id}\n"
            f"Scope: {incident.scope.value}\n"
            f"Root Cause: {incident.root_cause}\n"
            f"Trigger: {incident.trigger_type.value}\n"
            f"Affected Devices: {', '.join(incident.affected_device_ids)}\n"
            f"VLAN: {incident.vlan_id or 'All'}\n"
            f"Status: {incident.status.value}\n"
            f"{assigned_line}"
            f"Summary: {incident.summary}\n"
            f"{details_block}"
            f"Timestamp (UTC): {utcnow().isoformat()}\n"
        )

        record = AlertRecord(
            id=alert_id,
            incident_id=incident.id,
            recipient=recipient_str,
            subject=subject,
            body=body,
            is_escalation=is_escalation,
            dispatched_at=utcnow(),
            delivery_status="PENDING",
        )

        self._deliver(record, recipients_list)
        self.alerts.append(record)
        return record

    def send_resolution_alert(
        self,
        incident: Incident,
        device_details: Optional[List[Dict[str, Any]]] = None,
    ) -> AlertRecord:
        """
        Dispatches an incident closure notification once automated recovery verifies health.
        """
        alert_id = f"ALT-{uuid.uuid4().hex[:8].upper()}"
        recipients_list = self._get_target_recipients(incident, is_escalation=False)
        recipient_str = ", ".join(recipients_list)
        details_block = self._format_device_details_block(device_details)

        subject = f"[INCIDENT RESOLVED] {incident.scope.value} Recovered: {incident.root_cause}"
        body = (
            f"Incident ID: {incident.id}\n"
            f"Scope: {incident.scope.value}\n"
            f"Root Cause: {incident.root_cause}\n"
            f"Trigger: {incident.trigger_type.value}\n"
            f"Recovered Devices: {', '.join(incident.affected_device_ids)}\n"
            f"Status: {incident.status.value}\n"
            f"Resolution Notes: {incident.resolution_notes or 'Automatically resolved and verified'}\n"
            f"{details_block}"
            f"Resolved At (UTC): {incident.resolved_at.isoformat() if incident.resolved_at else utcnow().isoformat()}\n"
        )

        record = AlertRecord(
            id=alert_id,
            incident_id=incident.id,
            recipient=recipient_str,
            subject=subject,
            body=body,
            is_escalation=False,
            dispatched_at=utcnow(),
            delivery_status="PENDING",
        )

        self._deliver(record, recipients_list)
        self.alerts.append(record)
        return record

    def send_test_email(self, recipient_email: Optional[str] = None) -> AlertRecord:
        target = (recipient_email or self._smtp_config.get("oncall_email") or "").strip()
        if not target:
            raise ValueError("No recipient email configured. Set On-Call Engineer Email first.")

        mode = (self._smtp_config.get("delivery_mode") or "GMAIL_SMTP").upper()
        if mode == "GOOGLE_APPS_SCRIPT":
            script_url = (self._smtp_config.get("apps_script_url") or "").strip()
            if not script_url:
                raise ValueError("Google Apps Script Web App URL (`https://script.google.com/macros/s/.../exec`) is required.")
            if not script_url.startswith("https://script.google.com/"):
                raise ValueError("Invalid Web App URL. It must start with `https://script.google.com/macros/s/`.")
        elif mode == "BREVO_API":
            api_key = (self._smtp_config.get("brevo_api_key") or "").strip()
            sender = (self._smtp_config.get("sender_email") or self._smtp_config.get("smtp_user") or "").strip()
            if not api_key or not sender:
                raise ValueError("Verified Sender Email and Brevo API Key (`xkeysib-...`) are required for Brevo delivery.")
        else:
            smtp_user = (self._smtp_config.get("smtp_user") or "").strip()
            smtp_pass = (self._smtp_config.get("smtp_password") or "").strip()
            if not smtp_user or not smtp_pass:
                raise ValueError("Gmail Address (Sender / Login) and 16-character Gmail App Password are required for Gmail SMTP.")

        alert_id = f"ALT-{uuid.uuid4().hex[:8].upper()}"
        record = AlertRecord(
            id=alert_id,
            incident_id="SMTP-TEST",
            recipient=target,
            subject="[NOC ALERT TEST] On-Call Escalation Email Channel Verified",
            body=(
                "This is a live test alert from your Autonomous Network Monitoring & Self-Healing System.\n\n"
                f"Delivery Transport: {mode}\n"
                f"On-Call Engineer: {self._smtp_config.get('oncall_name')}\n"
                f"Timestamp (UTC): {utcnow().isoformat()}\n"
            ),
            is_escalation=False,
            dispatched_at=utcnow(),
            delivery_status="PENDING",
        )
        self._deliver(record, [target], force_smtp=True)
        self.alerts.append(record)
        return record

    def _deliver_via_brevo(self, record: AlertRecord, to_list: List[str], sender_email: str, api_key: str) -> None:
        payload = {
            "sender": {"name": "NOC Self-Healing Monitor", "email": sender_email},
            "to": [{"email": addr} for addr in to_list],
            "subject": record.subject,
            "textContent": record.body,
        }
        req = urllib.request.Request(
            "https://api.brevo.com/v3/smtp/email",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "api-key": api_key,
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "NOC-Monitor/1.1",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                resp.read()
                if 200 <= resp.status < 300:
                    record.delivery_status = "SENT_BREVO"
                    logger.info(f"Alert {record.id} SENT via Brevo API to {record.recipient}")
                    return
                record.delivery_status = "BREVO_FAILED"
                record.error = f"HTTP {resp.status}"
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", errors="ignore")
            try:
                err_msg = json.loads(raw).get("message") or raw
            except Exception:
                err_msg = raw or str(e)
            record.delivery_status = "BREVO_FAILED"
            record.error = f"Brevo HTTP {e.code}: {err_msg}"
            logger.error(f"Alert {record.id} Brevo delivery failed: {record.error}")
        except Exception as e:
            record.delivery_status = "BREVO_FAILED"
            record.error = str(e)
            logger.error(f"Alert {record.id} Brevo delivery failed: {e}")

    def _deliver_via_apps_script(self, record: AlertRecord, to_list: List[str], webhook_url: str) -> None:
        payload = {
            "to": ", ".join(to_list),
            "subject": record.subject,
            "body": record.body,
        }
        req = urllib.request.Request(
            webhook_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw = resp.read().decode("utf-8", errors="ignore").strip()
                lower_raw = raw.lower()
                if "accounts.google.com" in lower_raw or lower_raw.startswith("<!doctype") or "<html" in lower_raw:
                    record.delivery_status = "APPS_SCRIPT_FAILED"
                    record.error = "Google returned a login page. Re-deploy your Apps Script Web App with Execute as: Me and Who has access: Anyone."
                    logger.error(f"Alert {record.id} Apps Script permission error: {record.error}")
                    return
                try:
                    parsed = json.loads(raw) if raw else {"ok": True}
                    if isinstance(parsed, dict) and parsed.get("ok") is False:
                        record.delivery_status = "APPS_SCRIPT_FAILED"
                        record.error = str(parsed.get("error") or "Apps Script returned ok=false")
                        logger.error(f"Alert {record.id} Apps Script failed: {record.error}")
                        return
                except Exception:
                    pass
                record.delivery_status = "SENT_APPS_SCRIPT"
                logger.info(f"Alert {record.id} SENT via Google Apps Script to {record.recipient}")
        except Exception as e:
            record.delivery_status = "APPS_SCRIPT_FAILED"
            record.error = str(e)
            logger.error(f"Alert {record.id} Apps Script delivery failed: {e}")

    def _deliver(self, record: AlertRecord, recipients_list: Optional[List[str]] = None, force_smtp: bool = False) -> None:
        smtp_enabled = bool(self._smtp_config.get("smtp_enabled", False)) or force_smtp
        mode = (self._smtp_config.get("delivery_mode") or "GMAIL_SMTP").upper()
        smtp_user = (self._smtp_config.get("smtp_user") or "").strip()
        smtp_pass = (self._smtp_config.get("smtp_password") or "").strip()
        brevo_key = (self._smtp_config.get("brevo_api_key") or "").strip()
        script_url = (self._smtp_config.get("apps_script_url") or "").strip()
        smtp_host = (self._smtp_config.get("smtp_host") or "smtp.gmail.com").strip()
        smtp_port = int(self._smtp_config.get("smtp_port") or 587)
        use_tls = bool(self._smtp_config.get("smtp_use_tls", True))
        sender = (self._smtp_config.get("sender_email") or smtp_user or "noc-monitor@localhost").strip()
        to_list = recipients_list or [r.strip() for r in record.recipient.split(",") if r.strip()]

        if smtp_enabled and mode == "GOOGLE_APPS_SCRIPT" and script_url and to_list:
            self._deliver_via_apps_script(record, to_list, script_url)
            return

        if smtp_enabled and mode == "BREVO_API" and brevo_key and sender and to_list:
            self._deliver_via_brevo(record, to_list, sender, brevo_key)
            return

        if smtp_enabled and smtp_user and smtp_pass and to_list:
            try:
                msg = EmailMessage()
                msg["From"] = sender
                msg["To"] = ", ".join(to_list)
                msg["Subject"] = record.subject
                msg.set_content(record.body)

                ctx = ssl.create_default_context()
                if smtp_port == 465:
                    with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=10, context=ctx) as server:
                        server.ehlo()
                        server.login(smtp_user, smtp_pass)
                        server.send_message(msg)
                else:
                    with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
                        server.ehlo()
                        if use_tls:
                            server.starttls(context=ctx)
                            server.ehlo()
                        server.login(smtp_user, smtp_pass)
                        server.send_message(msg)

                record.delivery_status = "SENT_SMTP"
                logger.info(f"Alert {record.id} SENT via SMTP ({smtp_host}:{smtp_port}) to {record.recipient}")
                return
            except (smtplib.SMTPServerDisconnected, smtplib.SMTPAuthenticationError) as e:
                hints = []
                if len(smtp_pass) != 16:
                    hints.append(f"Entered password has {len(smtp_pass)} chars, whereas a Google App Password is exactly 16 characters (regular account passwords are rejected).")
                domain = smtp_user.split("@")[-1].lower() if "@" in smtp_user else ""
                if domain and domain not in ("gmail.com", "googlemail.com"):
                    hints.append(f"Custom/college domain '@{domain}' often blocks SMTP login via Workspace Admin policy — use a personal @gmail.com account with 2-Step Verification enabled.")
                detail = f"{e}" + (f" | {' '.join(hints)}" if hints else " | Verify 2-Step Verification and your 16-char Google App Password.")
                record.delivery_status = "SMTP_FAILED"
                record.error = detail
                logger.error(f"Alert {record.id} SMTP delivery failed: {detail}")
                return
            except Exception as e:
                record.delivery_status = "SMTP_FAILED"
                record.error = str(e)
                logger.error(f"Alert {record.id} SMTP delivery failed: {e}")
                return

        # Default non-SMTP local sink mode (preserves fast offline/test execution)
        record.delivery_status = "DELIVERED"
        logger.info(f"Alert {record.id} recorded for {record.recipient}: {record.subject}")

    async def send_incident_alert_async(
        self,
        incident: Incident,
        is_escalation: bool = False,
        device_details: Optional[List[Dict[str, Any]]] = None,
    ) -> AlertRecord:
        return await asyncio.to_thread(self.send_incident_alert, incident, is_escalation, device_details)
