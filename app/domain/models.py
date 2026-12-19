from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any
from app.domain.enums import (
    FaultStateEnum,
    TriggerType,
    RootCauseScope,
    MonitoringMode,
    DeviceRole,
    IncidentStatus,
    RecoveryStatus,
    PatchRiskLevel,
    PatchStatus,
)

def utcnow() -> datetime:
    return datetime.now(timezone.utc)

@dataclass
class Device:
    id: str
    name: str
    ip_address: str
    mac_address: str
    vlan_id: int
    mode: MonitoringMode
    role: DeviceRole = DeviceRole.HOST
    is_enabled: bool = True
    metadata: Dict[str, Any] = field(default_factory=dict)

@dataclass
class TelemetrySample:
    device_id: str
    trigger_type: TriggerType
    is_healthy: bool
    latency_ms: float = 0.0
    message: str = ""
    timestamp: datetime = field(default_factory=utcnow)

@dataclass
class TriggerEvaluation:
    trigger_type: TriggerType
    current_state: FaultStateEnum
    consecutive_failures: int
    consecutive_healthy: int
    last_evaluated: datetime
    last_state_change: datetime
    detail_message: str = ""

@dataclass
class DeviceFaultRecord:
    device_id: str
    triggers: Dict[TriggerType, TriggerEvaluation] = field(default_factory=dict)
    overall_state: FaultStateEnum = FaultStateEnum.HEALTHY

@dataclass
class Incident:
    id: str
    scope: RootCauseScope
    root_cause: str
    trigger_type: TriggerType
    vlan_id: Optional[int]
    affected_device_ids: List[str]
    status: IncidentStatus = IncidentStatus.OPEN
    created_at: datetime = field(default_factory=utcnow)
    updated_at: datetime = field(default_factory=utcnow)
    resolved_at: Optional[datetime] = None
    summary: str = ""
    assigned_to: Optional[str] = None
    assigned_email: Optional[str] = None
    resolution_notes: str = ""

@dataclass
class RecoveryAttempt:
    id: str
    incident_id: str
    device_id: str
    trigger_type: TriggerType
    action_name: str
    attempt_number: int
    max_retries: int
    status: RecoveryStatus
    executed_at: datetime = field(default_factory=utcnow)
    output_message: str = ""
    is_simulated: bool = True

@dataclass
class AlertRecord:
    id: str
    incident_id: str
    recipient: str
    subject: str
    body: str
    is_escalation: bool
    dispatched_at: datetime = field(default_factory=utcnow)
    delivery_status: str = "DELIVERED"
    error: Optional[str] = None

@dataclass
class InstalledVersionInfo:
    os_version: str
    firmware_version: str
    network_driver_version: str

@dataclass
class PatchAssessment:
    device_id: str
    installed: InstalledVersionInfo
    approved: InstalledVersionInfo
    risk_level: PatchRiskLevel
    status: PatchStatus
    risk_score: int
    diff_summary: List[str] = field(default_factory=list)
    scheduled_window: Optional[str] = None
    deployed_at: Optional[datetime] = None
    rollback_at: Optional[datetime] = None
    health_score_post_patch: float = 100.0
    notes: str = ""

