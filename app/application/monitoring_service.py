import asyncio
import time
from typing import Dict, List, Optional
from datetime import datetime, timezone
from app.domain.enums import (
    DeviceRole,
    FaultStateEnum,
    TriggerType,
    RootCauseScope,
    IncidentStatus,
    RecoveryStatus,
)
from app.infrastructure.persistence.database import SessionLocal
from app.infrastructure.persistence.models import SystemConfigEntity
from app.domain.models import (
    Device,
    TelemetrySample,
    TriggerEvaluation,
    DeviceFaultRecord,
    Incident
)
from app.domain.state_machine import HysteresisStateMachine
from app.domain.correlation import TopologyGraph, IncidentCorrelator
from app.infrastructure.telemetry.host_telemetry import RealHostTelemetryCollector
from app.infrastructure.telemetry.lan_monitor import RealLanDeviceMonitor
from app.infrastructure.telemetry.fleet_simulator import SimulatedFleetManager
from app.application.recovery_service import RecoveryService
from app.application.alert_service import AlertService
from app.application.patch_service import PatchManagementService
from app.application.documentation_service import documentation_service
from app.core.config import settings
from app.core.logging import logger

def utcnow():
    return datetime.now(timezone.utc)

class MonitoringOrchestrator:
    """
    Central Orchestrator combining:
    1. Telemetry & Discovery (Real Wi-Fi + Simulated Fleet)
    2. Deterministic State Engine with 3-fail/2-healthy Hysteresis
    3. Topology Graph & Incident Correlation
    4. Policy-driven Recovery Engine (Cooldown + Bounded Retries)
    5. Asynchronous Alerting Engine
    6. Patch Management Engine
    """

    def __init__(self, include_simulated_fleet: Optional[bool] = None):
        self.state_machine = HysteresisStateMachine(
            failures_to_confirm=settings.failures_to_confirm,
            healthy_to_resolve=settings.healthy_to_resolve
        )
        self.topology = TopologyGraph()
        self.correlator = IncidentCorrelator(self.topology)
        self.include_simulated_fleet: bool = (
            settings.include_simulated_fleet
            if include_simulated_fleet is None
            else bool(include_simulated_fleet)
        )

        # Telemetry providers
        self.host_collector = RealHostTelemetryCollector()
        self.lan_monitor = RealLanDeviceMonitor(self.host_collector)
        self.fleet_simulator = SimulatedFleetManager()

        # Application services
        self.recovery_service = RecoveryService()
        self.alert_service = AlertService()
        self.patch_service = PatchManagementService()

        # Device registry and state stores
        self.devices: Dict[str, Device] = {}
        self.fault_records: Dict[str, DeviceFaultRecord] = {}
        self.active_incidents: Dict[str, Incident] = {}
        self.resolved_incidents: List[Incident] = []
        self._escalated_alert_sent: set = set()

        # Metrics
        self.cycle_count: int = 0
        self.last_cycle_duration_ms: float = 0.0
        self.telemetry_history: List[TelemetrySample] = []

        # Orchestration & workflow controls
        self.auto_recovery_enabled: bool = True
        self.background_paused: bool = False

        self._init_topology()

    def _init_topology(self):
        # Register real host
        real_dev = self.host_collector.get_or_create_device()
        self.devices[real_dev.id] = real_dev
        self.topology.add_device(real_dev)

        # Register simulated fleet only when explicitly enabled (offline simulation tests)
        if self.include_simulated_fleet:
            for d_id, dev in self.fleet_simulator.devices.items():
                self.devices[d_id] = dev
                self.topology.add_device(dev)

        # Register persisted real Home Wi-Fi / LAN devices
        for d_id, dev in self.lan_monitor.devices.items():
            self.devices[d_id] = dev
            self.topology.add_device(dev)

        # Apply persisted custom device display names across devices
        name_overrides = self._load_name_overrides()
        for d_id, custom_name in name_overrides.items():
            if d_id in self.devices and custom_name:
                self.devices[d_id].name = custom_name
                self.devices[d_id].metadata["custom_name"] = custom_name

        if self.include_simulated_fleet:
            solid_links = [
                ("isp-router-01", "gw-vlan-10"),
                ("gw-vlan-10", "gw-vlan-20"),
                ("gw-vlan-20", "dev-eng-101"),
                ("gw-vlan-20", "dev-eng-102"),
                ("gw-vlan-20", "dev-eng-103"),
                ("gw-vlan-20", "gw-vlan-30"),
                ("gw-vlan-30", "dev-lab-301"),
                ("gw-vlan-30", "dev-lab-302"),
            ]
            dashed_links = [
                ("gw-vlan-20", real_dev.id),
                ("gw-vlan-20", "dev-ops-201"),
                ("gw-vlan-20", "dev-ops-202"),
                ("dev-eng-101", "dev-eng-103"),
                ("dev-ops-202", "dev-eng-103"),
            ]
            for a, b in solid_links:
                self.topology.add_link(a, b, link_type="solid")
            for a, b in dashed_links:
                self.topology.add_link(a, b, link_type="dashed")
            for d_id in self.lan_monitor.devices:
                self.topology.add_link("gw-vlan-20", d_id, link_type="dashed")
        else:
            self._rebuild_live_links()

        # Initialize fault record for all devices
        for d_id in self.devices:
            rec = DeviceFaultRecord(device_id=d_id)
            for t_type in TriggerType:
                rec.triggers[t_type] = self.state_machine.create_initial_evaluation(t_type)
            self.fault_records[d_id] = rec

    def _get_live_hub_id(self) -> str:
        """Returns the primary GATEWAY device ID among live devices, or the real host ID."""
        for d_id, dev in self.devices.items():
            if dev.role == DeviceRole.GATEWAY:
                return d_id
        return self.host_collector.device_id

    def _rebuild_live_links(self) -> None:
        """Dynamically builds clean hub-and-spoke links among live devices only."""
        self.topology.links = []
        for nbrs in self.topology.adjacency.values():
            nbrs.clear()
        hub_id = self._get_live_hub_id()
        for d_id, dev in self.devices.items():
            if d_id == hub_id:
                continue
            link_type = "solid" if dev.role == DeviceRole.SWITCH else "dashed"
            self.topology.add_link(hub_id, d_id, link_type=link_type)

    def add_real_lan_device(
        self,
        name: str,
        ip_address: str,
        mac_address: str = "00:00:00:00:00:00",
        role: str = "HOST",
        port: Optional[int] = None,
        asset_code: Optional[str] = None,
    ) -> Device:
        dev = self.lan_monitor.register_device(
            name=name,
            ip_address=ip_address,
            mac_address=mac_address,
            role=role,
            port=port,
            asset_code=asset_code,
        )
        self.devices[dev.id] = dev
        self.topology.add_device(dev)
        if self.include_simulated_fleet:
            self.topology.add_link("gw-vlan-20", dev.id, link_type="dashed")
        else:
            self._rebuild_live_links()
        if dev.id not in self.fault_records:
            rec = DeviceFaultRecord(device_id=dev.id)
            for t_type in TriggerType:
                rec.triggers[t_type] = self.state_machine.create_initial_evaluation(t_type)
            self.fault_records[dev.id] = rec
        documentation_service.record(
            action_type="DEVICE_REGISTERED",
            summary=f"Registered Home Wi-Fi device {dev.name} ({dev.ip_address})",
            details=f"MAC={dev.mac_address} Role={dev.role.value} Mode={dev.mode.value}",
            device_id=dev.id,
            actor="NOC_ADMIN",
            status="SUCCESS",
        )
        return dev

    def remove_real_lan_device(self, device_id: str) -> bool:
        removed = self.lan_monitor.remove_device(device_id)
        if not removed:
            return False
        dev = self.devices.pop(device_id, None)
        self.fault_records.pop(device_id, None)
        self.topology.devices.pop(device_id, None)
        if dev and dev.vlan_id in self.topology.vlan_devices:
            self.topology.vlan_devices[dev.vlan_id] = [
                d for d in self.topology.vlan_devices[dev.vlan_id] if d != device_id
            ]
        self.topology.adjacency.pop(device_id, None)
        for nbrs in self.topology.adjacency.values():
            nbrs.discard(device_id)
        self.topology.links = [
            lnk for lnk in self.topology.links
            if lnk.get("source") != device_id and lnk.get("target") != device_id
        ]
        if not self.include_simulated_fleet:
            self._rebuild_live_links()
        documentation_service.record(
            action_type="DEVICE_REMOVED",
            summary=f"Removed Home Wi-Fi device {dev.name if dev else device_id}",
            device_id=device_id,
            actor="NOC_ADMIN",
            status="INFO",
        )
        return True

    def _load_name_overrides(self) -> Dict[str, str]:
        session = SessionLocal()
        try:
            row = session.query(SystemConfigEntity).filter_by(key="device_name_overrides").first()
            if row and isinstance(row.value_json, dict):
                return {str(k): str(v) for k, v in row.value_json.items() if v}
        except Exception:
            pass
        finally:
            session.close()
        return {}

    def _save_name_override(self, device_id: str, custom_name: str) -> None:
        session = SessionLocal()
        try:
            row = session.query(SystemConfigEntity).filter_by(key="device_name_overrides").first()
            cur = dict(row.value_json) if (row and isinstance(row.value_json, dict)) else {}
            cur[device_id] = custom_name
            if row:
                row.value_json = cur
            else:
                session.add(SystemConfigEntity(key="device_name_overrides", value_json=cur))
            session.commit()
        except Exception as e:
            session.rollback()
            logger.error(f"Failed saving device name override for {device_id}: {e}")
        finally:
            session.close()

    def rename_device(self, device_id: str, new_name: str, new_role: Optional[str] = None) -> Optional[Device]:
        dev = self.devices.get(device_id)
        if not dev:
            return None
        clean_name = (new_name or "").strip()
        if not clean_name:
            return dev

        old_name = dev.name
        if device_id in self.lan_monitor.devices:
            self.lan_monitor.rename_device(device_id, clean_name, new_role=new_role)
        else:
            dev.name = clean_name
            dev.metadata["custom_name"] = clean_name
            if new_role and new_role.upper() in DeviceRole.__members__:
                dev.role = DeviceRole[new_role.upper()]
            self._save_name_override(device_id, clean_name)

        self.topology.devices[device_id] = dev
        documentation_service.record(
            action_type="DEVICE_RENAMED",
            summary=f"Renamed device {device_id}: '{old_name}' -> '{clean_name}'",
            details=f"IP={dev.ip_address} Role={dev.role.value} Mode={dev.mode.value}",
            device_id=device_id,
            actor="NOC_ADMIN",
            status="SUCCESS",
        )
        return dev

    def _build_device_details(self, device_ids: List[str], trigger_type: TriggerType) -> List[Dict[str, str]]:
        details: List[Dict[str, str]] = []
        for d_id in device_ids:
            dev = self.devices.get(d_id)
            rec = self.fault_records.get(d_id)
            trig = rec.triggers.get(trigger_type) if rec else None
            details.append({
                "id": d_id,
                "name": dev.name if dev else d_id,
                "ip_address": dev.ip_address if dev else "-",
                "mac_address": dev.mac_address if dev else "-",
                "role": dev.role.value if dev else "-",
                "mode": dev.mode.value if dev else "-",
                "state": rec.overall_state.value if rec else "CONFIRMED",
                "detail": trig.detail_message if trig else "Health check failed",
            })
        return details

    def sync_lan_devices_auto(self, use_full_scan: bool = False) -> Dict[str, any]:
        """
        Automatically registers newly detected Home Wi-Fi / LAN devices onto the
        live topology map and updates IPs for known MAC addresses if DHCP changes.
        """
        self.lan_monitor.last_auto_discover_ts = time.time()
        self.lan_monitor.last_auto_discover_iso = utcnow().isoformat()

        neighbors = (
            self.lan_monitor.discover_home_wifi_devices(quick_sweep=True)
            if use_full_scan
            else self.lan_monitor.discover_arp_neighbors()
        )
        self.lan_monitor.last_discovered_count = len(neighbors)

        existing_by_ip = {d.ip_address: d for d in self.lan_monitor.devices.values()}
        existing_by_mac = {
            d.mac_address.upper(): d
            for d in self.lan_monitor.devices.values()
            if d.mac_address and d.mac_address.upper() != "00:00:00:00:00:00"
        }

        added: List[str] = []
        updated: List[str] = []
        for n in neighbors:
            ip = n["ip_address"]
            mac = (n.get("mac_address") or "00:00:00:00:00:00").upper()
            if ip in existing_by_ip:
                continue
            if mac in existing_by_mac:
                known = existing_by_mac[mac]
                old_ip = known.ip_address
                self.lan_monitor.update_device_ip(known.id, ip)
                existing_by_ip.pop(old_ip, None)
                existing_by_ip[ip] = known
                updated.append(known.id)
                documentation_service.record(
                    action_type="DEVICE_IP_UPDATED",
                    summary=f"Auto-updated DHCP IP for {known.name}: {old_ip} -> {ip}",
                    details=f"MAC={mac}",
                    device_id=known.id,
                    status="INFO",
                )
                continue

            if len(self.lan_monitor.devices) >= self.lan_monitor.MAX_AUTO_DEVICES:
                continue

            dev = self.add_real_lan_device(
                name=n.get("hostname") or ip,
                ip_address=ip,
                mac_address=mac,
                role=n.get("role") or "HOST",
            )
            existing_by_ip[ip] = dev
            if mac != "00:00:00:00:00:00":
                existing_by_mac[mac] = dev
            added.append(dev.id)

        return {
            "discovered": len(neighbors),
            "added": added,
            "updated": updated,
        }

    def run_monitoring_cycle(self) -> Dict[str, any]:
        """
        Executes one full monitoring cycle across all devices:
        Collects telemetry -> Updates state machine -> Correlates incidents -> Executes recovery/alerts.
        """
        start_time = time.perf_counter()
        self.cycle_count += 1

        # 0. Adapt automatically if host Wi-Fi changed or background LAN auto-discovery is enabled
        host_dev = self.devices.get(self.host_collector.device_id)
        if host_dev:
            saved_custom = host_dev.metadata.get("custom_name")
            if self.host_collector.sync_device_info(host_dev):
                if saved_custom:
                    host_dev.name = saved_custom
                documentation_service.record(
                    action_type="HOST_NETWORK_CHANGED",
                    summary=f"Host Wi-Fi adapted to {host_dev.name} ({host_dev.ip_address})",
                    details=f"MAC={host_dev.mac_address}",
                    device_id=host_dev.id,
                    status="INFO",
                )

        auto_cfg = self.lan_monitor.auto_discover_config
        if auto_cfg.get("enabled", False):
            interval = max(15, int(auto_cfg.get("interval_seconds", 30)))
            if (time.time() - self.lan_monitor.last_auto_discover_ts) >= interval:
                try:
                    self.sync_lan_devices_auto(use_full_scan=False)
                except Exception as e:
                    logger.error(f"Auto-discovery cycle error: {e}")

        # 1. Collect Telemetry
        # Real host read-only probes
        real_samples = self.host_collector.collect_all()

        # Real Home Wi-Fi / LAN registered devices
        lan_samples = self.lan_monitor.collect_all()

        # Simulated fleet (only when enabled)
        fleet_samples = self.fleet_simulator.collect_all() if self.include_simulated_fleet else {}

        all_samples: Dict[str, Dict[TriggerType, TelemetrySample]] = {}
        all_samples[self.host_collector.device_id] = real_samples
        for d_id, s_dict in lan_samples.items():
            all_samples[d_id] = s_dict
        for d_id, s_dict in fleet_samples.items():
            all_samples[d_id] = s_dict

        # Retain recent samples for historical telemetry log pagination (bounded buffer + SQLite ring buffer)
        cycle_samples: List[TelemetrySample] = []
        for dev_samples in all_samples.values():
            for sample in dev_samples.values():
                self.telemetry_history.append(sample)
                cycle_samples.append(sample)
        if len(self.telemetry_history) > 3000:
            self.telemetry_history = self.telemetry_history[-2000:]
        documentation_service.save_telemetry_samples(cycle_samples)

        # 2. Evaluate State Engine with Hysteresis
        state_changes = []
        for d_id, dev_samples in all_samples.items():
            dev_obj = self.devices.get(d_id)
            if dev_obj and not dev_obj.is_enabled:
                continue
            record = self.fault_records.get(d_id)
            if not record:
                continue

            for t_type, sample in dev_samples.items():
                eval_rec = record.triggers[t_type]
                eval_rec, changed = self.state_machine.transition(
                    eval_rec,
                    is_healthy=sample.is_healthy,
                    detail=sample.message
                )
                if changed:
                    state_changes.append((d_id, t_type, eval_rec.current_state))

            # Compute overall device state
            prev_overall = record.overall_state
            record.overall_state = self.state_machine.compute_overall_device_state(record.triggers)
            if record.overall_state != prev_overall:
                dev_label = dev_obj.name if dev_obj else d_id
                documentation_service.record(
                    action_type="STATE_TRANSITION",
                    summary=f"{dev_label} changed {prev_overall.value} -> {record.overall_state.value}",
                    details=f"Device={d_id} ({dev_obj.ip_address if dev_obj else 'N/A'})",
                    device_id=d_id,
                    status=record.overall_state.value,
                )

        # 3. Correlate Incidents
        new_incidents = self.correlator.correlate(self.fault_records)

        # Manage incident lifecycle
        for inc in new_incidents:
            # Check if matching incident already active
            matched_active: Optional[Incident] = None
            newly_affected: List[str] = []
            for act in self.active_incidents.values():
                if act.scope == inc.scope and act.trigger_type == inc.trigger_type and act.vlan_id == inc.vlan_id:
                    prev_ids = set(act.affected_device_ids)
                    newly_affected = [d for d in inc.affected_device_ids if d not in prev_ids]
                    act.affected_device_ids = inc.affected_device_ids
                    act.updated_at = utcnow()
                    matched_active = act
                    break

            if matched_active is None:
                self.active_incidents[inc.id] = inc
                logger.info(f"New incident detected: [{inc.scope.value}] {inc.root_cause}")
                documentation_service.save_incident(inc)
                documentation_service.record(
                    action_type="INCIDENT_CREATED",
                    summary=f"Incident {inc.id} OPEN [{inc.scope.value}]: {inc.root_cause}",
                    details=inc.summary,
                    incident_id=inc.id,
                    device_id=inc.affected_device_ids[0] if inc.affected_device_ids else None,
                    status="OPEN",
                )

                # 4. Trigger Alert (FR-ALT) with full device details to On-Call Engineer
                dev_details = self._build_device_details(inc.affected_device_ids, inc.trigger_type)
                alt = self.alert_service.send_incident_alert(inc, is_escalation=False, device_details=dev_details)
                documentation_service.save_alert(alt)
                documentation_service.record(
                    action_type="ALERT_SENT",
                    summary=f"[{alt.delivery_status}] Initial incident alert dispatched to {alt.recipient}",
                    details=alt.body,
                    incident_id=inc.id,
                    status=alt.delivery_status,
                )

                # 5. Trigger Policy-Driven Recovery (FR-REC)
                if self.auto_recovery_enabled:
                    self._execute_incident_recovery(inc)
            else:
                if newly_affected:
                    new_details = self._build_device_details(newly_affected, matched_active.trigger_type)
                    alt_add = self.alert_service.send_incident_alert(matched_active, is_escalation=False, device_details=new_details)
                    documentation_service.save_incident(matched_active)
                    documentation_service.save_alert(alt_add)
                    documentation_service.record(
                        action_type="ALERT_SENT",
                        summary=f"[{alt_add.delivery_status}] Newly downed device(s) {', '.join(newly_affected)} alerted to {alt_add.recipient}",
                        details=alt_add.body,
                        incident_id=matched_active.id,
                        status=alt_add.delivery_status,
                    )
                if self.auto_recovery_enabled and matched_active.status == IncidentStatus.OPEN:
                    # Continue bounded retry workflow on subsequent cycles until solved or escalated
                    self._execute_incident_recovery(matched_active)

        # Check for resolved incidents
        resolved_keys = []
        for inc_id, act in list(self.active_incidents.items()):
            still_failing = False
            for aff_id in act.affected_device_ids:
                rec = self.fault_records.get(aff_id)
                if rec and rec.overall_state in (FaultStateEnum.CONFIRMED, FaultStateEnum.SUSPECT):
                    still_failing = True
                    break

            if not still_failing:
                act.status = IncidentStatus.RESOLVED
                act.resolved_at = utcnow()
                if not act.resolution_notes:
                    act.resolution_notes = "Device verified UP across hysteresis recovery window; incident auto-closed."
                self.resolved_incidents.append(act)
                resolved_keys.append(inc_id)
                self._escalated_alert_sent.discard(inc_id)
                for aff_id in act.affected_device_ids:
                    self.recovery_service.reset_counters_for_device(aff_id, act.trigger_type)
                documentation_service.save_incident(act)
                res_details = self._build_device_details(act.affected_device_ids, act.trigger_type)
                alt = self.alert_service.send_resolution_alert(act, device_details=res_details)
                documentation_service.save_alert(alt)
                documentation_service.record(
                    action_type="INCIDENT_RESOLVED",
                    summary=f"Incident {inc_id} auto-closed (RESOLVED)",
                    details=act.resolution_notes,
                    incident_id=inc_id,
                    status="RESOLVED",
                )
                logger.info(f"Incident {inc_id} marked RESOLVED")

        for k in resolved_keys:
            self.active_incidents.pop(k, None)

        self.last_cycle_duration_ms = round((time.perf_counter() - start_time) * 1000.0, 2)

        return {
            "cycle": self.cycle_count,
            "duration_ms": self.last_cycle_duration_ms,
            "active_incidents_count": len(self.active_incidents),
            "total_devices": len(self.devices),
            "state_changes_count": len(state_changes)
        }

    def _execute_incident_recovery(self, inc: Incident):
        """
        Executes policy-driven recovery across every affected device of an incident,
        closes or heals solvable faults, and escalates unsolvable incidents to On-Call via Gmail.
        """
        attempts = []
        for aff_id in inc.affected_device_ids:
            dev = self.devices.get(aff_id)
            dev_mode = dev.mode.value if dev else "SIMULATED"
            target_ip = dev.ip_address if dev else None
            rec_att = self.recovery_service.execute_recovery(
                inc,
                aff_id,
                device_mode=dev_mode,
                target_ip=target_ip,
            )
            attempts.append(rec_att)
            if rec_att.status != RecoveryStatus.SKIPPED_COOLDOWN:
                documentation_service.save_recovery_attempt(rec_att)
                documentation_service.record(
                    action_type="RECOVERY_ATTEMPT",
                    summary=f"[{rec_att.status.value}] {rec_att.action_name} on {aff_id} (attempt {rec_att.attempt_number})",
                    details=rec_att.output_message,
                    incident_id=inc.id,
                    device_id=aff_id,
                    status=rec_att.status.value,
                )

            if rec_att.status == RecoveryStatus.SUCCESS:
                if dev_mode == "SIMULATED":
                    self.fleet_simulator.heal_fault(aff_id, inc.trigger_type)
                inc.resolution_notes = f"Automated recovery succeeded via {rec_att.action_name} on {aff_id}."
            elif rec_att.status == RecoveryStatus.ESCALATED:
                inc.status = IncidentStatus.ESCALATED
                if inc.id not in self._escalated_alert_sent:
                    self._escalated_alert_sent.add(inc.id)
                    esc_details = self._build_device_details(inc.affected_device_ids, inc.trigger_type)
                    alt = self.alert_service.send_incident_alert(inc, is_escalation=True, device_details=esc_details)
                    inc.resolution_notes = (
                        f"Unsolvable automatically after retry budget; assigned to "
                        f"{inc.assigned_to or 'On-Call Engineer'} ({inc.assigned_email or 'unconfigured'})."
                    )
                    documentation_service.save_incident(inc)
                    documentation_service.save_alert(alt)
                    documentation_service.record(
                        action_type="INCIDENT_ESCALATED",
                        summary=f"Incident {inc.id} ESCALATED & assigned to {inc.assigned_to or 'On-Call'}",
                        details=f"Assigned Email={inc.assigned_email} | {rec_att.output_message}",
                        incident_id=inc.id,
                        device_id=aff_id,
                        status="ESCALATED",
                    )
                    documentation_service.record(
                        action_type="EMAIL_DISPATCHED",
                        summary=f"[{alt.delivery_status}] On-call email to {alt.recipient}",
                        details=alt.body,
                        incident_id=inc.id,
                        device_id=aff_id,
                        status=alt.delivery_status,
                    )
        return attempts

    def trigger_recovery_for_active_incidents(self):
        """
        Explicitly executes recovery for all currently active OPEN incidents
        during staged incident-lifecycle verification when auto-recovery was paused.
        """
        results = []
        for inc in list(self.active_incidents.values()):
            if inc.status == IncidentStatus.OPEN:
                attempts = self._execute_incident_recovery(inc)
                results.extend(attempts)
        return results
