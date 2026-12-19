from datetime import datetime, timezone
from sqlalchemy import Column, String, Integer, Float, Boolean, DateTime, Text, JSON
from app.infrastructure.persistence.database import Base

def utcnow():
    return datetime.now(timezone.utc)

class SystemConfigEntity(Base):
    __tablename__ = "system_configs"

    key = Column(String(64), primary_key=True)
    value_json = Column(JSON, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)

class DeviceEntity(Base):
    __tablename__ = "devices"

    id = Column(String(64), primary_key=True)
    name = Column(String(128), nullable=False)
    ip_address = Column(String(64), nullable=False)
    mac_address = Column(String(64), nullable=False)
    vlan_id = Column(Integer, nullable=False)
    mode = Column(String(32), nullable=False)
    role = Column(String(32), default="HOST")
    is_enabled = Column(Boolean, default=True)
    metadata_json = Column(JSON, default=dict)

class TelemetryLogEntity(Base):
    __tablename__ = "telemetry_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    device_id = Column(String(64), nullable=False, index=True)
    trigger_type = Column(String(32), nullable=False)
    is_healthy = Column(Boolean, nullable=False)
    latency_ms = Column(Float, default=0.0)
    message = Column(Text, default="")
    timestamp = Column(DateTime, default=utcnow, index=True)

class IncidentEntity(Base):
    __tablename__ = "incidents"

    id = Column(String(64), primary_key=True)
    scope = Column(String(32), nullable=False)
    root_cause = Column(String(256), nullable=False)
    trigger_type = Column(String(32), nullable=False)
    vlan_id = Column(Integer, nullable=True)
    affected_device_ids = Column(JSON, nullable=False)
    status = Column(String(32), default="OPEN")
    summary = Column(Text, default="")
    assigned_to = Column(String(128), nullable=True)
    assigned_email = Column(String(128), nullable=True)
    resolution_notes = Column(Text, default="")
    created_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow)
    resolved_at = Column(DateTime, nullable=True)

class RecoveryLogEntity(Base):
    __tablename__ = "recovery_logs"

    id = Column(String(64), primary_key=True)
    incident_id = Column(String(64), nullable=False, index=True)
    device_id = Column(String(64), nullable=False)
    trigger_type = Column(String(32), nullable=False)
    action_name = Column(String(128), nullable=False)
    attempt_number = Column(Integer, nullable=False)
    max_retries = Column(Integer, nullable=False)
    status = Column(String(32), nullable=False)
    output_message = Column(Text, default="")
    is_simulated = Column(Boolean, default=True)
    executed_at = Column(DateTime, default=utcnow)

class AlertLogEntity(Base):
    __tablename__ = "alert_logs"

    id = Column(String(64), primary_key=True)
    incident_id = Column(String(64), nullable=False, index=True)
    recipient = Column(String(128), nullable=False)
    subject = Column(String(256), nullable=False)
    body = Column(Text, nullable=False)
    is_escalation = Column(Boolean, default=False)
    dispatched_at = Column(DateTime, default=utcnow)
    delivery_status = Column(String(32), default="DELIVERED")

class PatchLogEntity(Base):
    __tablename__ = "patch_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    device_id = Column(String(64), nullable=False, index=True)
    os_version = Column(String(128), nullable=False)
    firmware_version = Column(String(128), nullable=False)
    driver_version = Column(String(128), nullable=False)
    risk_level = Column(String(32), nullable=False)
    risk_score = Column(Integer, default=0)
    status = Column(String(32), nullable=False)
    notes = Column(Text, default="")
    timestamp = Column(DateTime, default=utcnow)

class UserEntity(Base):
    __tablename__ = "users"

    username = Column(String(64), primary_key=True)
    full_name = Column(String(128), nullable=False)
    role = Column(String(32), nullable=False, default="NOC_VIEWER")
    password_salt = Column(String(64), nullable=False)
    password_hash = Column(String(128), nullable=False)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=utcnow)
    last_login_at = Column(DateTime, nullable=True)

class AuthAuditLogEntity(Base):
    __tablename__ = "auth_audit_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    username = Column(String(64), nullable=False, index=True)
    role = Column(String(32), default="")
    event_type = Column(String(32), nullable=False)
    detail = Column(Text, default="")
    timestamp = Column(DateTime, default=utcnow, index=True)

class ActionDocumentEntity(Base):
    __tablename__ = "action_documentation"

    id = Column(Integer, primary_key=True, autoincrement=True)
    incident_id = Column(String(64), nullable=True, index=True)
    device_id = Column(String(64), nullable=True, index=True)
    action_type = Column(String(48), nullable=False, index=True)
    actor = Column(String(64), default="SYSTEM")
    status = Column(String(32), default="INFO")
    summary = Column(String(256), nullable=False)
    details = Column(Text, default="")
    timestamp = Column(DateTime, default=utcnow, index=True)
