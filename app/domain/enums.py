from enum import Enum

class FaultStateEnum(str, Enum):
    HEALTHY = "HEALTHY"
    SUSPECT = "SUSPECT"
    CONFIRMED = "CONFIRMED"
    RESOLVED = "RESOLVED"

class TriggerType(str, Enum):
    PHYSICAL_LINK = "PHYSICAL_LINK"
    DEFAULT_GATEWAY = "DEFAULT_GATEWAY"
    UPSTREAM_WAN = "UPSTREAM_WAN"
    DHCP_LEASE = "DHCP_LEASE"
    DNS_RESOLUTION = "DNS_RESOLUTION"

class RootCauseScope(str, Enum):
    HOST = "HOST"
    VLAN = "VLAN"
    ISP_UPSTREAM = "ISP_UPSTREAM"

class MonitoringMode(str, Enum):
    REAL_HOST = "REAL_HOST"
    REAL_LAN = "REAL_LAN"
    SIMULATED = "SIMULATED"

class DeviceRole(str, Enum):
    HOST = "HOST"
    GATEWAY = "GATEWAY"
    SWITCH = "SWITCH"
    ISP_ROUTER = "ISP_ROUTER"

class IncidentStatus(str, Enum):
    OPEN = "OPEN"
    RECOVERING = "RECOVERING"
    RESOLVED = "RESOLVED"
    ESCALATED = "ESCALATED"

class RecoveryStatus(str, Enum):
    PENDING = "PENDING"
    IN_PROGRESS = "IN_PROGRESS"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    ESCALATED = "ESCALATED"
    SKIPPED_COOLDOWN = "SKIPPED_COOLDOWN"

class PatchRiskLevel(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"

class PatchStatus(str, Enum):
    COMPLIANT = "COMPLIANT"
    OUTDATED = "OUTDATED"
    SCHEDULED = "SCHEDULED"
    DEPLOYING = "DEPLOYING"
    DEPLOYED = "DEPLOYED"
    HEALTH_VERIFYING = "HEALTH_VERIFYING"
    VERIFIED_HEALTHY = "VERIFIED_HEALTHY"
    DEGRADED = "DEGRADED"
    ROLLED_BACK = "ROLLED_BACK"

class UserRole(str, Enum):
    NOC_ADMIN = "NOC_ADMIN"
    NOC_VIEWER = "NOC_VIEWER"

