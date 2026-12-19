import asyncio
from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
from app.domain.enums import TriggerType, PatchStatus, FaultStateEnum, IncidentStatus
from app.domain.pagination import paginate_collection
from app.application.monitoring_service import MonitoringOrchestrator
from app.application.theme_service import theme_service
from app.application.auth_service import auth_service, SESSION_COOKIE_NAME, SESSION_TTL_SECONDS
from app.application.documentation_service import documentation_service
from app.api.v1.websocket import ws_manager
from app.core.config import settings

router = APIRouter()
orchestrator = MonitoringOrchestrator()

class LoginRequest(BaseModel):
    username: str
    password: str

class FaultInjectionRequest(BaseModel):
    target_device_id: Optional[str] = None
    target_vlan_id: Optional[int] = None
    trigger_type: Optional[str] = None
    cycles: int = 3
    message: str = "Manual fault injection"

class PatchActionRequest(BaseModel):
    simulate_health_drop: bool = False
    maintenance_window: str = "Window-Immediate"

class DeviceActivationRequest(BaseModel):
    is_enabled: Optional[bool] = None

class DeviceRenameRequest(BaseModel):
    name: str
    role: Optional[str] = None

class LanDiscoverRequest(BaseModel):
    quick_sweep: bool = True

class LanDeviceCreateRequest(BaseModel):
    name: str
    ip_address: str
    mac_address: str = "00:00:00:00:00:00"
    role: str = "HOST"
    port: Optional[int] = None
    asset_code: Optional[str] = None

class AutoDiscoverToggleRequest(BaseModel):
    enabled: bool
    interval_seconds: Optional[int] = None
    run_now: bool = True

class SmtpConfigRequest(BaseModel):
    smtp_enabled: Optional[bool] = None
    delivery_mode: Optional[str] = None
    smtp_host: Optional[str] = None
    smtp_port: Optional[int] = None
    smtp_use_tls: Optional[bool] = None
    smtp_user: Optional[str] = None
    smtp_password: Optional[str] = None
    brevo_api_key: Optional[str] = None
    apps_script_url: Optional[str] = None
    sender_email: Optional[str] = None
    oncall_name: Optional[str] = None
    oncall_email: Optional[str] = None

class TestEmailRequest(BaseModel):
    recipient_email: Optional[str] = None

class ThemeConfigRequest(BaseModel):
    preset_name: Optional[str] = None
    mode: Optional[str] = None
    primary_color: Optional[str] = None
    accent_color: Optional[str] = None
    bg_color: Optional[str] = None
    card_color: Optional[str] = None
    border_color: Optional[str] = None
    text_color: Optional[str] = None
    font_family: Optional[str] = None
    density: Optional[str] = None
    border_radius: Optional[str] = None

# =========================================================================
# AUTHENTICATION & RBAC ENDPOINTS
# =========================================================================
@router.post("/auth/login")
def login(req: LoginRequest, response: Response) -> Dict[str, Any]:
    user_info = auth_service.authenticate(req.username, req.password)
    if not user_info:
        raise HTTPException(status_code=401, detail="Invalid username or password")

    token = auth_service.create_session_token(user_info)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        max_age=SESSION_TTL_SECONDS,
        path="/",
    )
    return {"status": "AUTHENTICATED", "user": user_info}

@router.post("/auth/logout")
def logout(request: Request, response: Response) -> Dict[str, str]:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    user = auth_service.verify_session_token(token)
    if user:
        auth_service.record_audit_event(user["username"], user["role"], "LOGOUT", "Operator signed out")
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return {"status": "LOGGED_OUT"}

@router.get("/auth/me")
def get_current_user(request: Request) -> Dict[str, Any]:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    user = auth_service.verify_session_token(token)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user

@router.get("/auth/audit")
def get_auth_audit_logs(page: int = 1, page_size: int = 10) -> Dict[str, Any]:
    logs = auth_service.get_audit_logs(limit=200)
    return paginate_collection(logs, page=page, page_size=page_size)

# =========================================================================
# SYSTEM & KPI STATUS
# =========================================================================
@router.get("/status")
def get_system_status() -> Dict[str, Any]:
    active_inc = list(orchestrator.active_incidents.values())
    total_devs = len(orchestrator.devices)
    healthy_devs = sum(
        1 for r in orchestrator.fault_records.values()
        if r.overall_state.value == "HEALTHY"
    )
    compliance_rate = sum(
        1 for a in orchestrator.patch_service.assessments.values()
        if a.status in (PatchStatus.COMPLIANT, PatchStatus.VERIFIED_HEALTHY)
    ) / max(len(orchestrator.patch_service.assessments), 1) * 100.0

    return {
        "status": "OPERATIONAL",
        "cycle_count": orchestrator.cycle_count,
        "last_cycle_duration_ms": orchestrator.last_cycle_duration_ms,
        "total_devices": total_devs,
        "healthy_devices": healthy_devs,
        "active_incidents_count": len(active_inc),
        "patch_compliance_pct": round(compliance_rate, 1),
        "total_alerts_sent": len(orchestrator.alert_service.alerts),
        "total_recoveries_executed": len(orchestrator.recovery_service.history),
        "total_telemetry_samples": len(orchestrator.telemetry_history)
    }

# =========================================================================
# THEME CONFIGURATION API (ENTERPRISE CUSTOMIZATION)
# =========================================================================
@router.get("/config/theme")
def get_theme_config() -> Dict[str, Any]:
    return theme_service.get_theme()

@router.post("/config/theme")
def update_theme_config(req: ThemeConfigRequest) -> Dict[str, Any]:
    updates = {k: v for k, v in req.model_dump().items() if v is not None}
    saved = theme_service.update_theme(updates)
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            asyncio.create_task(ws_manager.broadcast({"event": "THEME_UPDATED", "theme": saved}))
    except Exception:
        pass
    return saved

# =========================================================================
# SERVER-SIDE PAGINATED DATASETS
# =========================================================================
@router.get("/devices")
def get_devices(
    page: int = 1,
    page_size: int = 10,
    search: Optional[str] = None,
    vlan_id: Optional[int] = None,
    state: Optional[str] = None,
    sort_by: str = "name",
    sort_order: str = "asc"
) -> Dict[str, Any]:
    all_devs = []
    for d_id, dev in orchestrator.devices.items():
        rec = orchestrator.fault_records.get(d_id)
        triggers_summary = {}
        if rec:
            for t_type, t_eval in rec.triggers.items():
                triggers_summary[t_type.value] = {
                    "state": t_eval.current_state.value,
                    "consecutive_failures": t_eval.consecutive_failures,
                    "consecutive_healthy": t_eval.consecutive_healthy,
                    "detail": t_eval.detail_message
                }
        all_devs.append({
            "id": dev.id,
            "name": dev.name,
            "ip_address": dev.ip_address,
            "mac_address": dev.mac_address,
            "vlan_id": dev.vlan_id,
            "mode": dev.mode.value,
            "role": dev.role.value,
            "is_enabled": dev.is_enabled,
            "overall_state": rec.overall_state.value if rec else "HEALTHY",
            "triggers": triggers_summary
        })

    # Server-side Filtering
    filtered = all_devs
    if search:
        s = search.lower().strip()
        filtered = [
            d for d in filtered
            if s in d["name"].lower() or s in d["ip_address"].lower() or s in d["mac_address"].lower() or s in d["id"].lower()
        ]
    if vlan_id is not None:
        filtered = [d for d in filtered if d["vlan_id"] == vlan_id]
    if state:
        filtered = [d for d in filtered if d["overall_state"].upper() == state.upper()]

    # Server-side Sorting
    reverse = (sort_order.lower() == "desc")
    filtered.sort(key=lambda x: str(x.get(sort_by, "")).lower(), reverse=reverse)

    # Server-side Pagination
    return paginate_collection(filtered, page=page, page_size=page_size)

@router.get("/topology")
def get_network_topology(vlan_id: Optional[int] = None) -> Dict[str, Any]:
    """
    Returns live network topology nodes, typed links (solid/dashed),
    device states (Up/Down/Suspect/Inactive), and analytics widget metrics.
    """
    nodes = []
    state_counts = {"up": 0, "down": 0, "suspect": 0, "inactive": 0}
    monitors_up = 0
    monitors_down = 0
    role_counts: Dict[str, int] = {}

    for d_id, dev in orchestrator.devices.items():
        rec = orchestrator.fault_records.get(d_id)
        overall = rec.overall_state.value if rec else "HEALTHY"
        triggers_summary = {}
        if rec:
            for t_type, t_eval in rec.triggers.items():
                triggers_summary[t_type.value] = {
                    "state": t_eval.current_state.value,
                    "consecutive_failures": t_eval.consecutive_failures,
                    "consecutive_healthy": t_eval.consecutive_healthy,
                    "detail": t_eval.detail_message,
                }
                if dev.is_enabled:
                    if t_eval.current_state == FaultStateEnum.CONFIRMED:
                        monitors_down += 1
                    else:
                        monitors_up += 1

        if not dev.is_enabled:
            state_counts["inactive"] += 1
        elif overall == "CONFIRMED":
            state_counts["down"] += 1
        elif overall == "SUSPECT":
            state_counts["suspect"] += 1
        else:
            state_counts["up"] += 1

        role_key = "REAL_HOST" if dev.mode.value == "REAL_HOST" else dev.role.value
        role_counts[role_key] = role_counts.get(role_key, 0) + 1

        if vlan_id is not None and dev.vlan_id != vlan_id:
            continue

        asset_code_map = {
            "isp-router-01": "AST-ISP-001",
            "gw-vlan-10": "AST-MDM-010",
            "gw-vlan-20": "AST-RTR-020",
            "gw-vlan-30": "AST-SW-030",
            "dev-eng-101": "AST-PC-101",
            "dev-eng-102": "AST-PC-102",
            "dev-eng-103": "AST-PRN-103",
            "dev-ops-201": "AST-LPT-201",
            "dev-ops-202": "AST-PHN-202",
            "dev-lab-301": "AST-TV-301",
            "dev-lab-302": "AST-CON-302",
            "real-host-wifi": "AST-HOST-WIFI",
        }
        if dev.mode.value in ("REAL_HOST", "REAL_LAN"):
            gw_ip = orchestrator.host_collector._gateway_cache or "192.168.1.1"
        elif dev.vlan_id == 0:
            gw_ip = "198.51.100.1"
        else:
            gw_ip = f"10.{dev.vlan_id}.1.1"

        nodes.append({
            "id": dev.id,
            "name": dev.name,
            "custom_name": bool(dev.metadata.get("custom_name")),
            "asset_code": dev.metadata.get("asset_code") or asset_code_map.get(dev.id, f"AST-{dev.id.upper()}"),
            "ip_address": dev.ip_address,
            "mac_address": dev.mac_address,
            "gateway_ip": gw_ip,
            "dns_server": "8.8.8.8 / 1.1.1.1",
            "vlan_id": dev.vlan_id,
            "mode": dev.mode.value,
            "role": dev.role.value,
            "is_enabled": dev.is_enabled,
            "overall_state": overall if dev.is_enabled else "INACTIVE",
            "is_up": dev.is_enabled and overall != "CONFIRMED",
            "triggers": triggers_summary,
        })

    visible_ids = {n["id"] for n in nodes}
    links = [
        lnk for lnk in orchestrator.topology.links
        if lnk["source"] in visible_ids and lnk["target"] in visible_ids
    ]

    total_devices = len(orchestrator.devices)
    monitored_devices = sum(1 for d in orchestrator.devices.values() if d.is_enabled)
    coverage_pct = round((monitored_devices / max(total_devices, 1)) * 100.0, 1)
    compliance_rate = sum(
        1 for a in orchestrator.patch_service.assessments.values()
        if a.status in (PatchStatus.COMPLIANT, PatchStatus.VERIFIED_HEALTHY)
    ) / max(len(orchestrator.patch_service.assessments), 1) * 100.0

    return {
        "nodes": nodes,
        "links": links,
        "analytics": {
            "device_states": state_counts,
            "active_monitors": {"up": monitors_up, "down": monitors_down},
            "role_composition": role_counts,
            "network_coverage": {
                "total_discovered": total_devices,
                "monitored": monitored_devices,
                "unmonitored": total_devices - monitored_devices,
                "coverage_pct": coverage_pct,
            },
            "patch_compliance_pct": round(compliance_rate, 1),
        },
    }

@router.post("/devices/{device_id}/activate")
async def set_device_activation(device_id: str, req: DeviceActivationRequest) -> Dict[str, Any]:
    """
    Activates or pauses monitoring on a selected network device.
    When activated without an explicit flag, ensures is_enabled=True.
    """
    dev = orchestrator.devices.get(device_id)
    if not dev:
        raise HTTPException(status_code=404, detail=f"Device '{device_id}' not found")

    dev.is_enabled = True if req.is_enabled is None else bool(req.is_enabled)
    summary = orchestrator.run_monitoring_cycle() if dev.is_enabled else {
        "cycle": orchestrator.cycle_count,
        "active_incidents_count": len(orchestrator.active_incidents),
        "total_devices": len(orchestrator.devices),
    }
    await ws_manager.broadcast({"event": "CYCLE_COMPLETED", "summary": summary})
    rec = orchestrator.fault_records.get(device_id)
    return {
        "device_id": dev.id,
        "name": dev.name,
        "is_enabled": dev.is_enabled,
        "overall_state": (rec.overall_state.value if rec else "HEALTHY") if dev.is_enabled else "INACTIVE",
    }

@router.get("/incidents")
def get_incidents(
    page: int = 1,
    page_size: int = 10,
    scope: Optional[str] = None,
    status: Optional[str] = None,
    search: Optional[str] = None
) -> Dict[str, Any]:
    incidents = []
    # Combine active and resolved
    for inc in orchestrator.active_incidents.values():
        incidents.append({
            "id": inc.id,
            "scope": inc.scope.value,
            "root_cause": inc.root_cause,
            "trigger_type": inc.trigger_type.value,
            "vlan_id": inc.vlan_id,
            "affected_device_ids": inc.affected_device_ids,
            "status": inc.status.value,
            "assigned_to": inc.assigned_to,
            "assigned_email": inc.assigned_email,
            "resolution_notes": inc.resolution_notes,
            "created_at": inc.created_at.isoformat(),
            "resolved_at": None,
            "summary": inc.summary
        })
    for inc in reversed(orchestrator.resolved_incidents):
        incidents.append({
            "id": inc.id,
            "scope": inc.scope.value,
            "root_cause": inc.root_cause,
            "trigger_type": inc.trigger_type.value,
            "vlan_id": inc.vlan_id,
            "affected_device_ids": inc.affected_device_ids,
            "status": inc.status.value,
            "assigned_to": inc.assigned_to,
            "assigned_email": inc.assigned_email,
            "resolution_notes": inc.resolution_notes,
            "created_at": inc.created_at.isoformat(),
            "resolved_at": inc.resolved_at.isoformat() if inc.resolved_at else None,
            "summary": inc.summary
        })

    # Filter
    if scope:
        incidents = [i for i in incidents if i["scope"].upper() == scope.upper()]
    if status:
        incidents = [i for i in incidents if i["status"].upper() == status.upper()]
    if search:
        s = search.lower().strip()
        incidents = [
            i for i in incidents
            if s in i["id"].lower() or s in i["root_cause"].lower() or s in i["summary"].lower()
        ]

    paginated = paginate_collection(incidents, page=page, page_size=page_size)
    # Add active count metadata for convenient badge rendering
    paginated["active_count"] = len(orchestrator.active_incidents)
    return paginated

@router.get("/recovery/history")
def get_recovery_history(
    page: int = 1,
    page_size: int = 10,
    device_id: Optional[str] = None,
    status: Optional[str] = None
) -> Dict[str, Any]:
    history = [
        {
            "id": att.id,
            "incident_id": att.incident_id,
            "device_id": att.device_id,
            "trigger_type": att.trigger_type.value,
            "action_name": att.action_name,
            "attempt_number": att.attempt_number,
            "max_retries": att.max_retries,
            "status": att.status.value,
            "output_message": att.output_message,
            "executed_at": att.executed_at.isoformat()
        }
        for att in reversed(orchestrator.recovery_service.history)
    ]

    if device_id:
        history = [h for h in history if device_id.lower() in h["device_id"].lower()]
    if status:
        history = [h for h in history if h["status"].upper() == status.upper()]

    return paginate_collection(history, page=page, page_size=page_size)

@router.get("/alerts")
def get_alerts(
    page: int = 1,
    page_size: int = 10,
    is_escalation: Optional[bool] = None,
    search: Optional[str] = None
) -> Dict[str, Any]:
    alerts = [
        {
            "id": alt.id,
            "incident_id": alt.incident_id,
            "recipient": alt.recipient,
            "subject": alt.subject,
            "body": alt.body,
            "is_escalation": alt.is_escalation,
            "dispatched_at": alt.dispatched_at.isoformat(),
            "delivery_status": alt.delivery_status
        }
        for alt in reversed(orchestrator.alert_service.alerts)
    ]

    if is_escalation is not None:
        alerts = [a for a in alerts if a["is_escalation"] == is_escalation]
    if search:
        s = search.lower().strip()
        alerts = [a for a in alerts if s in a["subject"].lower() or s in a["id"].lower() or s in a["recipient"].lower()]

    return paginate_collection(alerts, page=page, page_size=page_size)

@router.get("/patches")
def get_patch_assessments(
    page: int = 1,
    page_size: int = 10,
    risk_level: Optional[str] = None,
    status: Optional[str] = None,
    search: Optional[str] = None
) -> Dict[str, Any]:
    items = []
    for d_id, ass in orchestrator.patch_service.assessments.items():
        items.append({
            "device_id": d_id,
            "installed": {
                "os": ass.installed.os_version,
                "firmware": ass.installed.firmware_version,
                "network_driver": ass.installed.network_driver_version
            },
            "approved": {
                "os": ass.approved.os_version,
                "firmware": ass.approved.firmware_version,
                "network_driver": ass.approved.network_driver_version
            },
            "risk_level": ass.risk_level.value,
            "risk_score": ass.risk_score,
            "status": ass.status.value,
            "diff_summary": ass.diff_summary,
            "scheduled_window": ass.scheduled_window,
            "health_score_post_patch": ass.health_score_post_patch,
            "notes": ass.notes
        })

    if risk_level:
        items = [p for p in items if p["risk_level"].upper() == risk_level.upper()]
    if status:
        items = [p for p in items if p["status"].upper() == status.upper()]
    if search:
        s = search.lower().strip()
        items = [p for p in items if s in p["device_id"].lower()]

    return paginate_collection(items, page=page, page_size=page_size)

@router.get("/telemetry/logs")
def get_telemetry_logs(
    page: int = 1,
    page_size: int = 25,
    device_id: Optional[str] = None,
    trigger_type: Optional[str] = None
) -> Dict[str, Any]:
    logs = [
        {
            "device_id": s.device_id,
            "trigger_type": s.trigger_type.value,
            "is_healthy": s.is_healthy,
            "latency_ms": s.latency_ms,
            "message": s.message,
            "timestamp": s.timestamp.isoformat()
        }
        for s in reversed(orchestrator.telemetry_history)
    ]

    if device_id:
        logs = [l for l in logs if device_id.lower() in l["device_id"].lower()]
    if trigger_type:
        logs = [l for l in logs if trigger_type.upper() == l["trigger_type"].upper()]

    return paginate_collection(logs, page=page, page_size=page_size)

# =========================================================================
# ACTIONS & CONTROLS
# =========================================================================
@router.post("/patches/schedule/{device_id}")
def schedule_patch(device_id: str, req: PatchActionRequest) -> Dict[str, Any]:
    ass = orchestrator.patch_service.schedule_patch(
        device_id,
        maintenance_window=req.maintenance_window or "Window-Today-02:00",
    )
    documentation_service.save_patch_log(ass)
    documentation_service.record(
        action_type="PATCH_SCHEDULED",
        summary=f"Scheduled patch for {device_id} in {ass.scheduled_window}",
        details=ass.notes,
        device_id=device_id,
        actor="NOC_ADMIN",
        status=ass.status.value,
    )
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            asyncio.create_task(ws_manager.broadcast({
                "event": "PATCH_UPDATED",
                "device_id": device_id,
                "status": ass.status.value,
                "notes": ass.notes
            }))
    except Exception:
        pass
    return {"status": ass.status.value, "scheduled_window": ass.scheduled_window, "notes": ass.notes}

@router.post("/patches/deploy/{device_id}")
def deploy_patch(device_id: str, req: PatchActionRequest) -> Dict[str, Any]:
    ass = orchestrator.patch_service.deploy_patch_simulated(
        device_id,
        simulate_health_drop=req.simulate_health_drop
    )
    if not ass:
        raise HTTPException(status_code=404, detail="Device not found in patch inventory")

    documentation_service.save_patch_log(ass)
    documentation_service.record(
        action_type="PATCH_ROLLED_BACK" if ass.status == PatchStatus.ROLLED_BACK else "PATCH_DEPLOYED",
        summary=f"Patch {ass.status.value} on {device_id} (health={ass.health_score_post_patch}%)",
        details=ass.notes,
        device_id=device_id,
        actor="NOC_ADMIN",
        status=ass.status.value,
    )
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            asyncio.create_task(ws_manager.broadcast({
                "event": "PATCH_UPDATED",
                "device_id": device_id,
                "status": ass.status.value,
                "notes": ass.notes
            }))
    except Exception:
        pass
    return {"status": ass.status.value, "health_score_post_patch": ass.health_score_post_patch, "notes": ass.notes}

@router.post("/patches/rollback/{device_id}")
def rollback_patch(device_id: str) -> Dict[str, Any]:
    ass = orchestrator.patch_service.rollback_patch_simulated(device_id, reason="Manual operator rollback")
    if not ass:
        raise HTTPException(status_code=404, detail="Device not found in patch inventory")

    documentation_service.save_patch_log(ass)
    documentation_service.record(
        action_type="PATCH_ROLLED_BACK",
        summary=f"Manual patch rollback on {device_id}",
        details=ass.notes,
        device_id=device_id,
        actor="NOC_ADMIN",
        status=ass.status.value,
    )
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            asyncio.create_task(ws_manager.broadcast({
                "event": "PATCH_ROLLED_BACK",
                "device_id": device_id,
                "status": ass.status.value,
                "notes": ass.notes
            }))
    except Exception:
        pass
    return {"status": ass.status.value, "notes": ass.notes}

@router.post("/simulate/fault")
def inject_fault(req: FaultInjectionRequest) -> Dict[str, Any]:
    trig_enum = None
    if req.trigger_type:
        try:
            trig_enum = TriggerType[req.trigger_type]
        except KeyError:
            raise HTTPException(status_code=400, detail=f"Invalid trigger type: {req.trigger_type}")

    orchestrator.fleet_simulator.inject_fault(
        target_device_id=req.target_device_id,
        target_vlan_id=req.target_vlan_id,
        trigger_type=trig_enum,
        cycles=req.cycles,
        message=req.message
    )
    return {"status": "FAULT_INJECTED", "details": req.dict()}

@router.post("/simulate/clear")
def clear_faults() -> Dict[str, str]:
    orchestrator.fleet_simulator.clear_injections()
    orchestrator.auto_recovery_enabled = True
    orchestrator.background_paused = False
    return {"status": "INJECTIONS_CLEARED"}

@router.post("/monitor/tick")
async def trigger_cycle() -> Dict[str, Any]:
    summary = orchestrator.run_monitoring_cycle()
    await ws_manager.broadcast({
        "event": "CYCLE_COMPLETED",
        "summary": summary
    })
    return summary

# =========================================================================
# MULTI-NODE INCIDENT LIFECYCLE WORKFLOW ENDPOINT
# =========================================================================
MULTI_NODE_TARGET_IDS = [
    "dev-eng-101",
    "dev-eng-102",
    "dev-eng-103",
    "dev-ops-201",
    "dev-ops-202",
]

@router.post("/workflow/multi-node/{stage}")
async def run_multi_node_workflow_stage(stage: str) -> Dict[str, Any]:
    """
    Executes a single phase of the 5-system outage -> alert -> root-cause
    correlation -> self-healing -> incident closure workflow.
    """
    valid_stages = {"stage1_outage", "stage2_diagnose", "stage3_heal", "stage4_close", "reset"}
    if stage not in valid_stages:
        raise HTTPException(status_code=400, detail=f"Invalid workflow stage '{stage}'. Valid: {sorted(valid_stages)}")

    if stage != "reset" and any(d_id not in orchestrator.devices for d_id in MULTI_NODE_TARGET_IDS):
        raise HTTPException(
            status_code=400,
            detail="Simulated multi-VLAN fleet is disabled in live-only mode (include_simulated_fleet: false). Run with the simulated fleet enabled (e.g. test_scenarios.py) to execute the 5-host outage pipeline.",
        )

    if stage == "reset":
        orchestrator.fleet_simulator.clear_injections()
        orchestrator.auto_recovery_enabled = True
        orchestrator.background_paused = False
        for _ in range(3):
            if any(
                orchestrator.fault_records[d_id].overall_state != FaultStateEnum.HEALTHY
                for d_id in MULTI_NODE_TARGET_IDS
                if d_id in orchestrator.fault_records
            ):
                orchestrator.run_monitoring_cycle()
        summary = {
            "cycle": orchestrator.cycle_count,
            "active_incidents_count": len(orchestrator.active_incidents),
            "total_devices": len(orchestrator.devices),
        }
        await ws_manager.broadcast({"event": "CYCLE_COMPLETED", "summary": summary})
        return {"stage": "RESET_COMPLETE", **summary}

    if stage == "stage1_outage":
        # Start from a clean healthy baseline for the 5 target systems
        orchestrator.fleet_simulator.clear_injections()
        orchestrator.background_paused = True
        orchestrator.auto_recovery_enabled = False

        for _ in range(3):
            if any(
                orchestrator.fault_records[d_id].overall_state != FaultStateEnum.HEALTHY
                for d_id in MULTI_NODE_TARGET_IDS
                if d_id in orchestrator.fault_records
            ):
                orchestrator.run_monitoring_cycle()

        # Inject UPSTREAM_WAN outage across 5 systems (VLAN 10 & VLAN 20)
        for d_id in MULTI_NODE_TARGET_IDS:
            orchestrator.fleet_simulator.inject_fault(
                target_device_id=d_id,
                trigger_type=TriggerType.UPSTREAM_WAN,
                cycles=20,
                message="Upstream ISP WAN carrier outage (5 systems impacted)",
                auto_heal=True,
            )

        cycle_progression = []
        last_summary = {}
        for idx in range(1, settings.failures_to_confirm + 1):
            last_summary = orchestrator.run_monitoring_cycle()
            sample_state = orchestrator.fault_records[MULTI_NODE_TARGET_IDS[0]].overall_state.value
            if idx < settings.failures_to_confirm:
                cycle_progression.append(f"Cycle {idx}: 5 systems -> {sample_state} ({idx}/{settings.failures_to_confirm} failed probes, alert suppressed by hysteresis)")
            else:
                cycle_progression.append(f"Cycle {idx}: 5 systems -> {sample_state} ({idx}/{settings.failures_to_confirm} failed probes) -> Incident Raised & Alert Dispatched")

        await ws_manager.broadcast({"event": "CYCLE_COMPLETED", "summary": last_summary})

        active_list = list(orchestrator.active_incidents.values())
        inc = next((i for i in reversed(active_list) if set(MULTI_NODE_TARGET_IDS).issubset(set(i.affected_device_ids))), active_list[-1] if active_list else None)
        latest_alert = orchestrator.alert_service.alerts[-1] if orchestrator.alert_service.alerts else None

        affected_devices = []
        for d_id in MULTI_NODE_TARGET_IDS:
            dev = orchestrator.devices[d_id]
            rec = orchestrator.fault_records[d_id]
            wan_eval = rec.triggers[TriggerType.UPSTREAM_WAN]
            affected_devices.append({
                "id": dev.id,
                "name": dev.name,
                "ip_address": dev.ip_address,
                "vlan_id": dev.vlan_id,
                "overall_state": rec.overall_state.value,
                "trigger_state": wan_eval.current_state.value,
                "consecutive_failures": wan_eval.consecutive_failures,
            })

        return {
            "stage": "STAGE_1_OUTAGE_AND_ALERT",
            "affected_count": len(affected_devices),
            "affected_devices": affected_devices,
            "cycle_progression": cycle_progression,
            "incident": {
                "id": inc.id,
                "scope": inc.scope.value,
                "status": inc.status.value,
                "root_cause": inc.root_cause,
                "trigger_type": inc.trigger_type.value,
                "affected_device_ids": inc.affected_device_ids,
                "created_at": inc.created_at.isoformat(),
            } if inc else None,
            "alert": {
                "id": latest_alert.id,
                "subject": latest_alert.subject,
                "recipient": latest_alert.recipient,
                "delivery_status": latest_alert.delivery_status,
                "dispatched_at": latest_alert.dispatched_at.isoformat(),
            } if latest_alert else None,
        }

    if stage == "stage2_diagnose":
        active_list = list(orchestrator.active_incidents.values())
        inc = next((i for i in reversed(active_list) if i.status == IncidentStatus.OPEN), None)
        if not inc:
            raise HTTPException(status_code=400, detail="No active OPEN incident found. Execute Stage 1 first.")

        evidence = []
        vlans = set()
        for d_id in inc.affected_device_ids:
            dev = orchestrator.devices.get(d_id)
            rec = orchestrator.fault_records.get(d_id)
            if not dev or not rec:
                continue
            vlans.add(dev.vlan_id)
            evidence.append({
                "device_id": dev.id,
                "name": dev.name,
                "vlan_id": dev.vlan_id,
                "physical_link": rec.triggers[TriggerType.PHYSICAL_LINK].current_state.value,
                "default_gateway": rec.triggers[TriggerType.DEFAULT_GATEWAY].current_state.value,
                "upstream_wan": rec.triggers[TriggerType.UPSTREAM_WAN].current_state.value,
                "dhcp_lease": rec.triggers[TriggerType.DHCP_LEASE].current_state.value,
                "dns_resolution": rec.triggers[TriggerType.DNS_RESOLUTION].current_state.value,
            })

        policy_cfg = settings.recovery_policies.get(inc.trigger_type.value, {})
        return {
            "stage": "STAGE_2_ROOT_CAUSE_ANALYSIS",
            "incident_id": inc.id,
            "scope": inc.scope.value,
            "root_cause": inc.root_cause,
            "summary": inc.summary,
            "alarm_consolidation": f"{len(inc.affected_device_ids)} failing systems across {len(vlans)} VLANs (VLAN {', '.join(str(v) for v in sorted(vlans))}) consolidated into 1 incident ({len(inc.affected_device_ids)}:1 reduction)",
            "diagnosis_reasoning": "Local PHYSICAL_LINK and DEFAULT_GATEWAY probes remain HEALTHY on all 5 hosts while UPSTREAM_WAN fails concurrently across VLAN 10 and VLAN 20, ruling out individual host NICs or VLAN switches and isolating the root cause to the External ISP / Upstream WAN carrier.",
            "evidence": evidence,
            "remediation_plan": {
                "trigger_type": inc.trigger_type.value,
                "action_name": policy_cfg.get("action_name", "notify_upstream_provider"),
                "simulated_action": policy_cfg.get("simulated_action", "simulated_wan_route_switch"),
                "max_retries": policy_cfg.get("max_retries", 2),
                "cooldown_seconds": policy_cfg.get("cooldown_seconds", 30),
                "description": policy_cfg.get("description", "Automated upstream failover"),
            },
        }

    if stage == "stage3_heal":
        active_list = list(orchestrator.active_incidents.values())
        inc = next((i for i in reversed(active_list) if i.status == IncidentStatus.OPEN), None)
        if not inc:
            raise HTTPException(status_code=400, detail="No active OPEN incident found. Execute Stage 1 first.")

        orchestrator.auto_recovery_enabled = True
        attempts = orchestrator.trigger_recovery_for_active_incidents()

        summary = {
            "cycle": orchestrator.cycle_count,
            "active_incidents_count": len(orchestrator.active_incidents),
            "total_devices": len(orchestrator.devices),
        }
        await ws_manager.broadcast({"event": "CYCLE_COMPLETED", "summary": summary})

        return {
            "stage": "STAGE_3_SELF_HEALING",
            "incident_id": inc.id,
            "attempts_executed": [
                {
                    "id": att.id,
                    "device_id": att.device_id,
                    "action_name": att.action_name,
                    "attempt_number": att.attempt_number,
                    "max_retries": att.max_retries,
                    "status": att.status.value,
                    "output_message": att.output_message,
                }
                for att in attempts
            ],
            "remaining_active_injections": len(orchestrator.fleet_simulator.active_injections),
            "message": f"Self-healing executed across {len(attempts)} systems; simulated network outage automatically solved.",
        }

    # stage4_close
    cycle_progression = []
    last_summary = {}
    for idx in range(1, settings.healthy_to_resolve + 2):
        last_summary = orchestrator.run_monitoring_cycle()
        sample_state = orchestrator.fault_records[MULTI_NODE_TARGET_IDS[0]].overall_state.value
        if idx < settings.healthy_to_resolve:
            cycle_progression.append(f"Verification Cycle {idx}: Healthy probe ({idx}/{settings.healthy_to_resolve}) -> {sample_state}")
        elif idx == settings.healthy_to_resolve:
            cycle_progression.append(f"Verification Cycle {idx}: Healthy probe ({idx}/{settings.healthy_to_resolve}) -> {sample_state} & Incident CLOSED")
        else:
            cycle_progression.append(f"Verification Cycle {idx}: Steady state verified -> {sample_state}")

    orchestrator.background_paused = False
    await ws_manager.broadcast({"event": "CYCLE_COMPLETED", "summary": last_summary})

    closed_inc = orchestrator.resolved_incidents[-1] if orchestrator.resolved_incidents else None
    res_alert = next(
        (a for a in reversed(orchestrator.alert_service.alerts) if "[INCIDENT RESOLVED]" in a.subject),
        None,
    )
    devices_status = [
        {
            "id": d_id,
            "name": orchestrator.devices[d_id].name,
            "vlan_id": orchestrator.devices[d_id].vlan_id,
            "overall_state": orchestrator.fault_records[d_id].overall_state.value,
        }
        for d_id in MULTI_NODE_TARGET_IDS
    ]

    return {
        "stage": "STAGE_4_VERIFIED_AND_CLOSED",
        "cycle_progression": cycle_progression,
        "closed_incident": {
            "id": closed_inc.id,
            "scope": closed_inc.scope.value,
            "root_cause": closed_inc.root_cause,
            "status": closed_inc.status.value,
            "affected_device_ids": closed_inc.affected_device_ids,
            "created_at": closed_inc.created_at.isoformat(),
            "resolved_at": closed_inc.resolved_at.isoformat() if closed_inc.resolved_at else None,
        } if closed_inc else None,
        "resolution_alert": {
            "id": res_alert.id,
            "subject": res_alert.subject,
            "dispatched_at": res_alert.dispatched_at.isoformat(),
        } if res_alert else None,
        "devices_status": devices_status,
        "active_incidents_count": len(orchestrator.active_incidents),
    }


# =========================================================================
# HOME WI-FI / REAL LAN MONITORING, GMAIL SMTP & ACTION DOCUMENTATION
# =========================================================================

@router.post("/lan/discover")
def discover_lan_devices(req: Optional[LanDiscoverRequest] = None) -> Dict[str, Any]:
    """Scans the local Home Wi-Fi /24 subnet to discover reachable devices."""
    quick = req.quick_sweep if req else True
    local_ip, gw_ip = orchestrator.lan_monitor._get_local_subnet_and_gateway()
    discovered = orchestrator.lan_monitor.discover_home_wifi_devices(quick_sweep=quick)
    documentation_service.record(
        action_type="LAN_DISCOVERY",
        summary=f"Scanned Home Wi-Fi subnet ({local_ip}/24); found {len(discovered)} reachable device(s)",
        details=f"Gateway={gw_ip} QuickSweep={quick}",
        actor="NOC_ADMIN",
        status="INFO",
    )
    return {
        "host_ip": local_ip,
        "gateway_ip": gw_ip,
        "discovered": discovered,
        "count": len(discovered),
    }


@router.get("/lan/devices")
def list_real_lan_devices() -> Dict[str, Any]:
    """Lists all registered real Home Wi-Fi / LAN devices and their live status."""
    items = []
    for d_id, dev in orchestrator.lan_monitor.devices.items():
        rec = orchestrator.fault_records.get(d_id)
        overall = rec.overall_state.value if rec else "HEALTHY"
        items.append({
            "id": dev.id,
            "name": dev.name,
            "ip_address": dev.ip_address,
            "mac_address": dev.mac_address,
            "role": dev.role.value,
            "mode": dev.mode.value,
            "is_enabled": dev.is_enabled,
            "overall_state": overall if dev.is_enabled else "INACTIVE",
            "is_up": dev.is_enabled and overall != "CONFIRMED",
            "asset_code": dev.metadata.get("asset_code", ""),
            "tcp_port": dev.metadata.get("tcp_port"),
        })
    return {"items": items, "total": len(items)}


@router.post("/lan/devices")
async def register_real_lan_device(req: LanDeviceCreateRequest) -> Dict[str, Any]:
    """Registers a real Home Wi-Fi / LAN device into active monitoring and topology."""
    if not req.ip_address or not req.ip_address.strip():
        raise HTTPException(status_code=400, detail="Valid IP address or hostname is required")
    dev = orchestrator.add_real_lan_device(
        name=req.name,
        ip_address=req.ip_address,
        mac_address=req.mac_address,
        role=req.role,
        port=req.port,
        asset_code=req.asset_code,
    )
    summary = orchestrator.run_monitoring_cycle()
    await ws_manager.broadcast({"event": "CYCLE_COMPLETED", "summary": summary})
    rec = orchestrator.fault_records.get(dev.id)
    return {
        "status": "registered",
        "device": {
            "id": dev.id,
            "name": dev.name,
            "ip_address": dev.ip_address,
            "mac_address": dev.mac_address,
            "role": dev.role.value,
            "mode": dev.mode.value,
            "overall_state": rec.overall_state.value if rec else "HEALTHY",
        },
    }


@router.delete("/lan/devices/{device_id}")
async def unregister_real_lan_device(device_id: str) -> Dict[str, Any]:
    """Removes a registered real Home Wi-Fi / LAN device from active monitoring."""
    if not orchestrator.remove_real_lan_device(device_id):
        raise HTTPException(status_code=404, detail="Real LAN device not found")
    await ws_manager.broadcast({"event": "TOPOLOGY_UPDATED", "device_id": device_id})
    return {"status": "removed", "device_id": device_id}


@router.get("/lan/auto-discover")
def get_lan_auto_discover() -> Dict[str, Any]:
    """Returns whether automatic background Home Wi-Fi discovery is enabled."""
    return orchestrator.lan_monitor.get_auto_discover_config()


@router.patch("/devices/{device_id}")
@router.patch("/lan/devices/{device_id}")
async def rename_monitored_device(device_id: str, req: DeviceRenameRequest) -> Dict[str, Any]:
    """Updates a device's custom identification name (and optional role) persistently."""
    clean_name = (req.name or "").strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="Device name cannot be empty")
    dev = orchestrator.rename_device(device_id, clean_name, new_role=req.role)
    if not dev:
        raise HTTPException(status_code=404, detail="Device not found")
    await ws_manager.broadcast({"event": "TOPOLOGY_UPDATED", "device_id": device_id, "name": dev.name})
    return {
        "status": "renamed",
        "device": {
            "id": dev.id,
            "name": dev.name,
            "ip_address": dev.ip_address,
            "mac_address": dev.mac_address,
            "role": dev.role.value,
            "mode": dev.mode.value,
        },
    }


@router.post("/lan/auto-discover")
async def toggle_lan_auto_discover(req: AutoDiscoverToggleRequest) -> Dict[str, Any]:
    """Enables/disables automatic background discovery and DHCP MAC-IP tracking."""
    cfg = orchestrator.lan_monitor.set_auto_discover_config(
        enabled=req.enabled,
        interval_seconds=req.interval_seconds,
    )
    sync_result = None
    if req.enabled and req.run_now:
        sync_result = orchestrator.sync_lan_devices_auto(use_full_scan=True)
        summary = orchestrator.run_monitoring_cycle()
        await ws_manager.broadcast({"event": "CYCLE_COMPLETED", "summary": summary})
        cfg = orchestrator.lan_monitor.get_auto_discover_config()

    documentation_service.record(
        action_type="AUTO_DISCOVERY_TOGGLED",
        summary=f"Automatic Wi-Fi discovery set to {'ENABLED' if req.enabled else 'DISABLED'}",
        details=f"Interval={cfg['interval_seconds']}s Sync={sync_result}",
        actor="NOC_ADMIN",
        status="SUCCESS" if req.enabled else "INFO",
    )
    return {**cfg, "sync": sync_result}


@router.get("/config/smtp")
def get_smtp_configuration() -> Dict[str, Any]:
    """Returns current Gmail/SMTP and On-Call Engineer settings with masked credentials."""
    return orchestrator.alert_service.get_smtp_config(mask_password=True)


@router.post("/config/smtp")
def update_smtp_configuration(req: SmtpConfigRequest) -> Dict[str, Any]:
    """Updates Gmail SMTP and On-Call Engineer escalation settings persistently."""
    updates = req.model_dump(exclude_none=True) if hasattr(req, "model_dump") else req.dict(exclude_none=True)
    updated = orchestrator.alert_service.update_smtp_config(updates)
    documentation_service.record(
        action_type="SMTP_CONFIG_UPDATED",
        summary=f"Updated Gmail/On-Call alert configuration (enabled={updated.get('smtp_enabled')})",
        details=f"Host={updated.get('smtp_host')}:{updated.get('smtp_port')} OnCall={updated.get('oncall_name')} <{updated.get('oncall_email')}>",
        actor="NOC_ADMIN",
        status="SUCCESS",
    )
    return updated


@router.post("/alerts/test-email")
def send_test_oncall_email(req: Optional[TestEmailRequest] = None) -> Dict[str, Any]:
    """Sends a live test email through Gmail SMTP to verify on-call escalation delivery."""
    try:
        alt = orchestrator.alert_service.send_test_email(req.recipient_email if req else None)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    documentation_service.save_alert(alt)
    documentation_service.record(
        action_type="TEST_EMAIL_SENT",
        summary=f"[{alt.delivery_status}] Test alert email to {alt.recipient}",
        details=alt.error or alt.subject,
        actor="NOC_ADMIN",
        status=alt.delivery_status,
    )
    return {
        "id": alt.id,
        "recipient": alt.recipient,
        "subject": alt.subject,
        "delivery_status": alt.delivery_status,
        "error": alt.error,
        "dispatched_at": alt.dispatched_at.isoformat(),
    }


@router.get("/documentation/actions")
def get_action_documentation(
    page: int = 1,
    page_size: int = 15,
    incident_id: Optional[str] = None,
    device_id: Optional[str] = None,
    action_type: Optional[str] = None,
    search: Optional[str] = None,
) -> Dict[str, Any]:
    """Returns paginated audit documentation of all monitoring, resolution, escalation, and email actions."""
    logs = documentation_service.get_logs(
        incident_id=incident_id,
        device_id=device_id,
        action_type=action_type,
        search=search,
        limit=500,
    )
    return paginate_collection(logs, page=page, page_size=page_size)


@router.get("/documentation/export")
def export_action_documentation(incident_id: Optional[str] = None) -> PlainTextResponse:
    """Exports documented monitoring, incident, recovery, escalation, and email actions as Markdown."""
    md = documentation_service.export_markdown(incident_id=incident_id)
    return PlainTextResponse(
        content=md,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="noc_action_documentation.md"'},
    )
