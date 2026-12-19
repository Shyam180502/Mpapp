import uuid
from typing import Dict, List, Optional
from app.domain.enums import (
    FaultStateEnum,
    TriggerType,
    RootCauseScope,
    DeviceRole,
    IncidentStatus
)
from app.domain.models import Device, Incident, DeviceFaultRecord

class TopologyGraph:
    """
    Lightweight, deterministic network topology representation:
    ISP Gateway -> Core Switch -> VLAN Gateways / Switches -> Monitored Endpoints.
    """
    def __init__(self):
        self.devices: Dict[str, Device] = {}
        # vlan_id -> list of device_ids
        self.vlan_devices: Dict[int, List[str]] = {}
        # adjacency: node_id -> set of connected node_ids
        self.adjacency: Dict[str, set] = {}
        # typed links for visual topology rendering: list of {source, target, link_type}
        self.links: List[Dict[str, str]] = []

    def add_device(self, device: Device):
        self.devices[device.id] = device
        if device.vlan_id not in self.vlan_devices:
            self.vlan_devices[device.vlan_id] = []
        if device.id not in self.vlan_devices[device.vlan_id]:
            self.vlan_devices[device.vlan_id].append(device.id)
        if device.id not in self.adjacency:
            self.adjacency[device.id] = set()

    def add_link(self, node_a_id: str, node_b_id: str, link_type: str = "solid"):
        if node_a_id in self.adjacency and node_b_id in self.adjacency:
            if node_b_id not in self.adjacency[node_a_id]:
                self.links.append({"source": node_a_id, "target": node_b_id, "link_type": link_type})
            self.adjacency[node_a_id].add(node_b_id)
            self.adjacency[node_b_id].add(node_a_id)

    def get_vlan_peers(self, device_id: str) -> List[Device]:
        device = self.devices.get(device_id)
        if not device:
            return []
        peer_ids = [d_id for d_id in self.vlan_devices.get(device.vlan_id, []) if d_id != device_id]
        return [self.devices[d_id] for d_id in peer_ids if d_id in self.devices]

class IncidentCorrelator:
    """
    Topology-Based Incident Correlation Engine (FR-COR-001 to FR-COR-005):
    Evaluates confirmed faults across the topology to classify:
      1. ISP / Upstream Outage:
         Upstream WAN fails across multiple VLANs while physical link & gateway are healthy.
      2. VLAN-Wide Failure:
         Multiple devices on the same VLAN fail together (e.g. gateway unreachable / link down).
      3. Isolated Host Fault:
         Single device on a VLAN fails while its peer devices remain healthy.
    """

    def __init__(self, topology: TopologyGraph):
        self.topology = topology

    def correlate(self, fault_records: Dict[str, DeviceFaultRecord]) -> List[Incident]:
        """
        Correlates fault records into consolidated incidents.
        """
        incidents: List[Incident] = []
        now_id = lambda: f"INC-{uuid.uuid4().hex[:8].upper()}"

        # Collect devices with CONFIRMED faults
        confirmed_devices: Dict[str, DeviceFaultRecord] = {
            d_id: rec for d_id, rec in fault_records.items()
            if rec.overall_state == FaultStateEnum.CONFIRMED
        }

        if not confirmed_devices:
            return []

        # -------------------------------------------------------------
        # Scenario 1: ISP / Upstream Outage (FR-COR-004)
        # Check if WAN failures occur across devices in multiple VLAN segments
        # while local link and default gateway remain healthy.
        # -------------------------------------------------------------
        wan_failed_devices = []
        wan_affected_vlans = set()

        for d_id, rec in confirmed_devices.items():
            wan_trigger = rec.triggers.get(TriggerType.UPSTREAM_WAN)
            link_trigger = rec.triggers.get(TriggerType.PHYSICAL_LINK)
            gw_trigger = rec.triggers.get(TriggerType.DEFAULT_GATEWAY)

            link_ok = (link_trigger is None or link_trigger.current_state != FaultStateEnum.CONFIRMED)
            gw_ok = (gw_trigger is None or gw_trigger.current_state != FaultStateEnum.CONFIRMED)

            if wan_trigger and wan_trigger.current_state == FaultStateEnum.CONFIRMED and link_ok and gw_ok:
                wan_failed_devices.append(d_id)
                dev = self.topology.devices.get(d_id)
                if dev:
                    wan_affected_vlans.add(dev.vlan_id)

        # Cross-segment WAN failure or >= 2 VLANs affected indicates upstream outage
        if len(wan_affected_vlans) >= 2 or (len(wan_failed_devices) >= 2 and len(wan_affected_vlans) >= 1):
            incidents.append(Incident(
                id=now_id(),
                scope=RootCauseScope.ISP_UPSTREAM,
                root_cause="External ISP / Upstream WAN Carrier Outage",
                trigger_type=TriggerType.UPSTREAM_WAN,
                vlan_id=None,
                affected_device_ids=wan_failed_devices,
                status=IncidentStatus.OPEN,
                summary=f"Upstream WAN connectivity failed across {len(wan_affected_vlans)} VLAN segments affecting {len(wan_failed_devices)} devices. Local links and gateways healthy."
            ))
            # Remove handled devices from further grouping
            for d_id in wan_failed_devices:
                confirmed_devices.pop(d_id, None)

        if not confirmed_devices:
            return incidents

        # -------------------------------------------------------------
        # Group remaining confirmed devices by VLAN
        # -------------------------------------------------------------
        devices_by_vlan: Dict[int, List[str]] = {}
        for d_id in confirmed_devices:
            dev = self.topology.devices.get(d_id)
            v_id = dev.vlan_id if dev else 0
            if v_id not in devices_by_vlan:
                devices_by_vlan[v_id] = []
            devices_by_vlan[v_id].append(d_id)

        for vlan_id, vlan_dev_ids in devices_by_vlan.items():
            total_vlan_devices = len(self.topology.vlan_devices.get(vlan_id, []))

            # ---------------------------------------------------------
            # Scenario 2: VLAN-Wide Failure (FR-COR-003)
            # Multiple devices failed on same segment (or majority of VLAN)
            # ---------------------------------------------------------
            if len(vlan_dev_ids) >= 2 or (total_vlan_devices > 0 and len(vlan_dev_ids) == total_vlan_devices):
                # Identify prominent trigger
                prominent_trigger = TriggerType.DEFAULT_GATEWAY
                for d_id in vlan_dev_ids:
                    rec = confirmed_devices[d_id]
                    for t_type, t_eval in rec.triggers.items():
                        if t_eval.current_state == FaultStateEnum.CONFIRMED:
                            prominent_trigger = t_type
                            break

                incidents.append(Incident(
                    id=now_id(),
                    scope=RootCauseScope.VLAN,
                    root_cause=f"VLAN-{vlan_id} Access Switch or Segment Gateway Failure",
                    trigger_type=prominent_trigger,
                    vlan_id=vlan_id,
                    affected_device_ids=vlan_dev_ids,
                    status=IncidentStatus.OPEN,
                    summary=f"Concurrent failure on VLAN {vlan_id} affecting {len(vlan_dev_ids)} devices. Access switch or segment gateway unreachable."
                ))

            # ---------------------------------------------------------
            # Scenario 3: Isolated Host Fault (FR-COR-002)
            # Only one device failed while peers on the VLAN remain healthy
            # ---------------------------------------------------------
            else:
                single_id = vlan_dev_ids[0]
                rec = confirmed_devices[single_id]
                dev = self.topology.devices.get(single_id)
                dev_name = dev.name if dev else single_id

                primary_trigger = TriggerType.PHYSICAL_LINK
                for t_type, t_eval in rec.triggers.items():
                    if t_eval.current_state == FaultStateEnum.CONFIRMED:
                        primary_trigger = t_type
                        break

                incidents.append(Incident(
                    id=now_id(),
                    scope=RootCauseScope.HOST,
                    root_cause=f"Isolated host failure on {dev_name} ({primary_trigger.value})",
                    trigger_type=primary_trigger,
                    vlan_id=vlan_id,
                    affected_device_ids=[single_id],
                    status=IncidentStatus.OPEN,
                    summary=f"Device {dev_name} on VLAN {vlan_id} failed check {primary_trigger.value} while peers remain operational."
                ))

        return incidents

