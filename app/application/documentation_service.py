from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.core.logging import logger
from app.domain.models import AlertRecord, Incident, PatchAssessment, RecoveryAttempt, TelemetrySample
from app.infrastructure.persistence.database import SessionLocal, init_db
from app.infrastructure.persistence.models import (
    ActionDocumentEntity,
    AlertLogEntity,
    IncidentEntity,
    PatchLogEntity,
    RecoveryLogEntity,
    TelemetryLogEntity,
)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class DocumentationService:
    """
    Persistent Action Documentation & Audit Ledger:
    Documents every operational event (device registration, fault confirmation,
    incident creation, resolution steps, automatic closure, escalation to on-call
    engineer, and email dispatch) into SQLite (`action_documentation` + domain tables).
    """

    def __init__(self):
        init_db()

    def record(
        self,
        action_type: str,
        summary: str,
        details: str = "",
        incident_id: Optional[str] = None,
        device_id: Optional[str] = None,
        actor: str = "AUTONOMIC_ENGINE",
        status: str = "INFO",
    ) -> Dict[str, Any]:
        session = SessionLocal()
        try:
            entity = ActionDocumentEntity(
                incident_id=incident_id,
                device_id=device_id,
                action_type=action_type,
                actor=actor,
                status=status,
                summary=summary[:255],
                details=details,
            )
            session.add(entity)
            session.commit()
            session.refresh(entity)
            return {
                "id": entity.id,
                "incident_id": entity.incident_id,
                "device_id": entity.device_id,
                "action_type": entity.action_type,
                "actor": entity.actor,
                "status": entity.status,
                "summary": entity.summary,
                "details": entity.details,
                "timestamp": entity.timestamp.isoformat() if entity.timestamp else utcnow().isoformat(),
            }
        except Exception as e:
            session.rollback()
            logger.error(f"Failed recording action documentation [{action_type}]: {e}")
            return {}
        finally:
            session.close()

    def get_logs(
        self,
        incident_id: Optional[str] = None,
        device_id: Optional[str] = None,
        action_type: Optional[str] = None,
        search: Optional[str] = None,
        limit: int = 300,
    ) -> List[Dict[str, Any]]:
        session = SessionLocal()
        try:
            q = session.query(ActionDocumentEntity).order_by(ActionDocumentEntity.id.desc())
            if incident_id:
                q = q.filter(ActionDocumentEntity.incident_id == incident_id)
            if device_id:
                q = q.filter(ActionDocumentEntity.device_id == device_id)
            if action_type:
                q = q.filter(ActionDocumentEntity.action_type == action_type.upper())

            rows = q.limit(limit).all()
            items = [
                {
                    "id": r.id,
                    "incident_id": r.incident_id,
                    "device_id": r.device_id,
                    "action_type": r.action_type,
                    "actor": r.actor,
                    "status": r.status,
                    "summary": r.summary,
                    "details": r.details,
                    "timestamp": r.timestamp.isoformat() if r.timestamp else None,
                }
                for r in rows
            ]
            if search:
                s = search.lower().strip()
                items = [
                    i for i in items
                    if s in (i["summary"] or "").lower()
                    or s in (i["details"] or "").lower()
                    or s in (i["incident_id"] or "").lower()
                    or s in (i["device_id"] or "").lower()
                ]
            return items
        finally:
            session.close()

    def export_markdown(self, incident_id: Optional[str] = None) -> str:
        logs = list(reversed(self.get_logs(incident_id=incident_id, limit=500)))
        title = f"# Incident Action Documentation Report ({incident_id})" if incident_id else "# Complete System Action Documentation Report"
        lines = [title, "", f"Generated (UTC): `{utcnow().isoformat()}`", ""]
        if not logs:
            lines.append("_No documented actions recorded yet._")
            return "\n".join(lines)

        lines.append("| # | Timestamp (UTC) | Action | Incident | Device | Actor | Status | Summary | Details |")
        lines.append("| :---: | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |")
        for row in logs:
            ts = (row.get("timestamp") or "")[:19].replace("T", " ")
            det = (row.get("details") or "").replace("\n", " ").replace("|", "/")
            summ = (row.get("summary") or "").replace("|", "/")
            lines.append(
                f"| {row['id']} | `{ts}` | `{row['action_type']}` | `{row.get('incident_id') or '-'}` | `{row.get('device_id') or '-'}` | {row.get('actor') or '-'} | **{row.get('status')}** | {summ} | {det} |"
            )
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Persistent Mirroring for Incidents, Recoveries, and Alerts
    # ------------------------------------------------------------------
    def save_incident(self, inc: Incident) -> None:
        session = SessionLocal()
        try:
            existing = session.query(IncidentEntity).filter_by(id=inc.id).first()
            if existing:
                existing.affected_device_ids = list(inc.affected_device_ids)
                existing.status = inc.status.value
                existing.summary = inc.summary
                existing.assigned_to = inc.assigned_to
                existing.assigned_email = inc.assigned_email
                existing.resolution_notes = inc.resolution_notes
                existing.updated_at = inc.updated_at
                existing.resolved_at = inc.resolved_at
            else:
                session.add(
                    IncidentEntity(
                        id=inc.id,
                        scope=inc.scope.value,
                        root_cause=inc.root_cause,
                        trigger_type=inc.trigger_type.value,
                        vlan_id=inc.vlan_id,
                        affected_device_ids=list(inc.affected_device_ids),
                        status=inc.status.value,
                        summary=inc.summary,
                        assigned_to=inc.assigned_to,
                        assigned_email=inc.assigned_email,
                        resolution_notes=inc.resolution_notes,
                        created_at=inc.created_at,
                        updated_at=inc.updated_at,
                        resolved_at=inc.resolved_at,
                    )
                )
            session.commit()
        except Exception as e:
            session.rollback()
            logger.error(f"Failed persisting incident {inc.id}: {e}")
        finally:
            session.close()

    def save_recovery_attempt(self, att: RecoveryAttempt) -> None:
        session = SessionLocal()
        try:
            existing = session.query(RecoveryLogEntity).filter_by(id=att.id).first()
            if not existing:
                session.add(
                    RecoveryLogEntity(
                        id=att.id,
                        incident_id=att.incident_id,
                        device_id=att.device_id,
                        trigger_type=att.trigger_type.value,
                        action_name=att.action_name,
                        attempt_number=att.attempt_number,
                        max_retries=att.max_retries,
                        status=att.status.value,
                        output_message=att.output_message,
                        is_simulated=att.is_simulated,
                        executed_at=att.executed_at,
                    )
                )
                session.commit()
        except Exception as e:
            session.rollback()
            logger.error(f"Failed persisting recovery attempt {att.id}: {e}")
        finally:
            session.close()

    def save_alert(self, alt: AlertRecord) -> None:
        session = SessionLocal()
        try:
            existing = session.query(AlertLogEntity).filter_by(id=alt.id).first()
            if not existing:
                session.add(
                    AlertLogEntity(
                        id=alt.id,
                        incident_id=alt.incident_id,
                        recipient=alt.recipient,
                        subject=alt.subject,
                        body=alt.body,
                        is_escalation=alt.is_escalation,
                        dispatched_at=alt.dispatched_at,
                        delivery_status=alt.delivery_status,
                    )
                )
                session.commit()
        except Exception as e:
            session.rollback()
            logger.error(f"Failed persisting alert {alt.id}: {e}")
        finally:
            session.close()

    def save_telemetry_samples(self, samples: List[TelemetrySample], max_rows: int = 3000, keep_rows: int = 2000) -> None:
        """Persists a batch of telemetry samples to SQLite with ring-buffer pruning."""
        if not samples:
            return
        real_samples = [
            s for s in samples
            if hasattr(s, "device_id") and hasattr(s, "trigger_type") and hasattr(s, "timestamp")
        ]
        if not real_samples:
            return
        session = SessionLocal()
        try:
            session.bulk_save_objects([
                TelemetryLogEntity(
                    device_id=s.device_id,
                    trigger_type=s.trigger_type.value,
                    is_healthy=bool(s.is_healthy),
                    latency_ms=float(s.latency_ms or 0.0),
                    message=s.message or "",
                    timestamp=s.timestamp,
                )
                for s in real_samples
            ])
            session.commit()
            total = session.query(TelemetryLogEntity.id).count()
            if total > max_rows:
                cutoff_row = (
                    session.query(TelemetryLogEntity.id)
                    .order_by(TelemetryLogEntity.id.desc())
                    .offset(keep_rows)
                    .limit(1)
                    .first()
                )
                if cutoff_row:
                    session.query(TelemetryLogEntity).filter(
                        TelemetryLogEntity.id <= cutoff_row[0]
                    ).delete(synchronize_session=False)
                    session.commit()
        except Exception as e:
            session.rollback()
            logger.error(f"Failed persisting telemetry batch: {e}")
        finally:
            session.close()

    def save_patch_log(self, ass: PatchAssessment) -> None:
        """Persists a patch assessment, schedule, deployment, or rollback snapshot to SQLite."""
        session = SessionLocal()
        try:
            session.add(
                PatchLogEntity(
                    device_id=ass.device_id,
                    os_version=ass.installed.os_version,
                    firmware_version=ass.installed.firmware_version,
                    driver_version=ass.installed.network_driver_version,
                    risk_level=ass.risk_level.value,
                    risk_score=int(ass.risk_score or 0),
                    status=ass.status.value,
                    notes=ass.notes or "",
                    timestamp=utcnow(),
                )
            )
            session.commit()
        except Exception as e:
            session.rollback()
            logger.error(f"Failed persisting patch log for {ass.device_id}: {e}")
        finally:
            session.close()


documentation_service = DocumentationService()

