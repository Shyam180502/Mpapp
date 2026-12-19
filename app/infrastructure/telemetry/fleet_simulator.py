import random
import time
from typing import Dict, List, Optional, Tuple
from app.domain.enums import TriggerType, MonitoringMode, DeviceRole
from app.domain.models import Device, TelemetrySample

class FaultInjectionRule:
    """
    Simulated fault condition applied to a device or VLAN or trigger.
    """
    def __init__(
        self,
        target_device_id: Optional[str] = None,
        target_vlan_id: Optional[int] = None,
        trigger_type: Optional[TriggerType] = None,
        remaining_cycles: int = 3,
        failure_message: str = "Injected fault condition",
        auto_heal: bool = False
    ):
        self.target_device_id = target_device_id
        self.target_vlan_id = target_vlan_id
        self.trigger_type = trigger_type
        self.remaining_cycles = remaining_cycles
        self.failure_message = failure_message
        self.auto_heal = auto_heal

class SimulatedFleetManager:
    """
    Simulated Multi-VLAN Fleet:
    - VLAN 10 (Engineering): Switch-10, GW-10, 3 Host Workstations
    - VLAN 20 (Operations): Switch-20, GW-20, 2 Host Servers
    - VLAN 30 (Guest / Lab): Switch-30, GW-30, 2 Test Terminals
    - Upstream ISP Gateway: Core Gateway connecting all VLANs to external WAN.
    Supports Fault Injection for TC-001 through TC-010.
    """

    def __init__(self):
        self.devices: Dict[str, Device] = {}
        self.active_injections: List[FaultInjectionRule] = []
        self._init_fleet()

    def _init_fleet(self):
        # VLAN 10
        self._add(Device("dev-eng-101", "WS-Eng-01", "10.10.1.11", "02:00:00:10:01:11", 10, MonitoringMode.SIMULATED))
        self._add(Device("dev-eng-102", "WS-Eng-02", "10.10.1.12", "02:00:00:10:01:12", 10, MonitoringMode.SIMULATED))
        self._add(Device("dev-eng-103", "WS-Eng-03", "10.10.1.13", "02:00:00:10:01:13", 10, MonitoringMode.SIMULATED))
        self._add(Device("gw-vlan-10", "Gateway-VLAN-10", "10.10.1.1", "02:00:00:10:00:01", 10, MonitoringMode.SIMULATED, DeviceRole.GATEWAY))

        # VLAN 20
        self._add(Device("dev-ops-201", "Svr-Ops-01", "10.20.1.21", "02:00:00:20:01:21", 20, MonitoringMode.SIMULATED))
        self._add(Device("dev-ops-202", "Svr-Ops-02", "10.20.1.22", "02:00:00:20:01:22", 20, MonitoringMode.SIMULATED))
        self._add(Device("gw-vlan-20", "Gateway-VLAN-20", "10.20.1.1", "02:00:00:20:00:01", 20, MonitoringMode.SIMULATED, DeviceRole.GATEWAY))

        # VLAN 30
        self._add(Device("dev-lab-301", "Lab-Node-01", "10.30.1.31", "02:00:00:30:01:31", 30, MonitoringMode.SIMULATED))
        self._add(Device("dev-lab-302", "Lab-Node-02", "10.30.1.32", "02:00:00:30:01:32", 30, MonitoringMode.SIMULATED))
        self._add(Device("gw-vlan-30", "Gateway-VLAN-30", "10.30.1.1", "02:00:00:30:00:01", 30, MonitoringMode.SIMULATED, DeviceRole.GATEWAY))

        # Upstream ISP Router
        self._add(Device("isp-router-01", "Core-ISP-Edge", "198.51.100.1", "02:00:00:FF:00:01", 0, MonitoringMode.SIMULATED, DeviceRole.ISP_ROUTER))

    def _add(self, dev: Device):
        self.devices[dev.id] = dev

    def inject_fault(
        self,
        target_device_id: Optional[str] = None,
        target_vlan_id: Optional[int] = None,
        trigger_type: Optional[TriggerType] = None,
        cycles: int = 3,
        message: str = "Manual injected fault",
        auto_heal: bool = False
    ):
        rule = FaultInjectionRule(
            target_device_id=target_device_id,
            target_vlan_id=target_vlan_id,
            trigger_type=trigger_type,
            remaining_cycles=cycles,
            failure_message=message,
            auto_heal=auto_heal
        )
        self.active_injections.append(rule)

    def heal_fault(self, device_id: str, trigger_type: Optional[TriggerType] = None) -> int:
        """
        Clears auto-healable fault injection rules matching a recovered device & trigger.
        Returns the number of rules removed.
        """
        dev = self.devices.get(device_id)
        remaining = []
        removed = 0
        for rule in self.active_injections:
            if not rule.auto_heal:
                remaining.append(rule)
                continue
            dev_match = (rule.target_device_id is None or rule.target_device_id == device_id)
            vlan_match = (rule.target_vlan_id is None or (dev is not None and rule.target_vlan_id == dev.vlan_id))
            trig_match = (rule.trigger_type is None or trigger_type is None or rule.trigger_type == trigger_type)
            if dev_match and vlan_match and trig_match:
                removed += 1
            else:
                remaining.append(rule)
        self.active_injections = remaining
        return removed

    def clear_injections(self):
        self.active_injections.clear()

    def tick_injections(self):
        remaining = []
        for rule in self.active_injections:
            rule.remaining_cycles -= 1
            if rule.remaining_cycles > 0:
                remaining.append(rule)
        self.active_injections = remaining

    def is_fault_injected(self, device: Device, trigger: TriggerType) -> Tuple[bool, str]:
        for rule in self.active_injections:
            dev_match = (rule.target_device_id is None or rule.target_device_id == device.id)
            vlan_match = (rule.target_vlan_id is None or rule.target_vlan_id == device.vlan_id)
            trigger_match = (rule.trigger_type is None or rule.trigger_type == trigger)

            if dev_match and vlan_match and trigger_match:
                return True, rule.failure_message
        return False, ""

    def collect_device_telemetry(self, device_id: str) -> Dict[TriggerType, TelemetrySample]:
        device = self.devices.get(device_id)
        if not device:
            return {}

        results = {}
        for trigger in TriggerType:
            injected, msg = self.is_fault_injected(device, trigger)
            if injected:
                sample = TelemetrySample(
                    device_id=device_id,
                    trigger_type=trigger,
                    is_healthy=False,
                    latency_ms=round(random.uniform(200.0, 500.0), 2),
                    message=f"[INJECTED FAULT] {msg}"
                )
            else:
                latency = round(random.uniform(1.2, 8.5), 2)
                sample = TelemetrySample(
                    device_id=device_id,
                    trigger_type=trigger,
                    is_healthy=True,
                    latency_ms=latency,
                    message=f"Simulated {trigger.value} healthy ({latency}ms)"
                )
            results[trigger] = sample
        return results

    def collect_all(self) -> Dict[str, Dict[TriggerType, TelemetrySample]]:
        out = {}
        for dev_id in self.devices:
            out[dev_id] = self.collect_device_telemetry(dev_id)
        # Advance cycle counter on active injections
        self.tick_injections()
        return out
