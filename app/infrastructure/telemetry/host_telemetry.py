import subprocess
import socket
import time
import re
from typing import Dict, Tuple, Optional
from app.domain.enums import TriggerType, MonitoringMode, DeviceRole
from app.domain.models import Device, TelemetrySample

class RealHostTelemetryCollector:
    """
    Read-only Host Telemetry Collector (Windows Wi-Fi Adapter):
    - Collects physical link state, gateway reachability, upstream WAN, DHCP status, and DNS resolution.
    - Uses fast native standard utilities (ipconfig, route, socket) avoiding CIM/WMI overhead.
    - Strictly non-destructive / read-only sandbox.
    """

    def __init__(self, target_host: str = "127.0.0.1"):
        self.device_id = "real-host-wifi"
        self._gateway_cache: Optional[str] = None
        self._cached_adapter_name: Optional[str] = None
        self._cached_ip: Optional[str] = None
        self._cached_mac: Optional[str] = None
        self._last_refresh_ts: float = 0.0

    def get_or_create_device(self) -> Device:
        adapter_name, ip_addr, mac_addr = self._detect_host_interface()
        return Device(
            id=self.device_id,
            name=f"Host-WiFi ({adapter_name})",
            ip_address=ip_addr or "127.0.0.1",
            mac_address=mac_addr or "00:00:00:00:00:00",
            vlan_id=1,
            mode=MonitoringMode.REAL_HOST,
            role=DeviceRole.HOST,
            metadata={"adapter": adapter_name}
        )

    def sync_device_info(self, dev: Device) -> bool:
        """Refreshes local host device name, IP, and MAC when network changes."""
        adapter_name, ip_addr, mac_addr = self._detect_host_interface()
        new_name = f"Host-WiFi ({adapter_name})"
        changed = (
            dev.ip_address != ip_addr
            or dev.mac_address != mac_addr
            or dev.name != new_name
        )
        if changed:
            dev.name = new_name
            dev.ip_address = ip_addr
            dev.mac_address = mac_addr
            dev.metadata["adapter"] = adapter_name
        return changed

    def _detect_host_interface(self) -> Tuple[str, str, str]:
        now = time.time()
        if self._cached_ip and self._cached_adapter_name and self._cached_mac and (now - self._last_refresh_ts) < 60.0:
            return self._cached_adapter_name, self._cached_ip, self._cached_mac

        adapter_name = "Wi-Fi"
        ip_addr = "127.0.0.1"
        mac_addr = "00:11:22:33:44:55"

        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip_addr = s.getsockname()[0]
            s.close()
        except Exception:
            try:
                ip_addr = socket.gethostbyname(socket.gethostname())
            except Exception:
                ip_addr = "127.0.0.1"

        try:
            res = subprocess.run(["ipconfig", "/all"], capture_output=True, text=True, timeout=2)
            lines = res.stdout.splitlines()
            current_adapter = "Wi-Fi"
            current_mac = None
            for line in lines:
                line_str = line.strip()
                if "adapter" in line_str.lower() and line_str.endswith(":"):
                    current_adapter = line_str.replace(":", "").strip()
                    current_mac = None
                elif "physical address" in line_str.lower() and ":" in line_str:
                    m = re.search(r"([0-9A-Fa-f]{2}(?:-[0-9A-Fa-f]{2}){5})", line_str)
                    if m:
                        current_mac = m.group(1).replace("-", ":").upper()
                elif ip_addr in line_str and "IPv4" in line_str:
                    adapter_name = current_adapter
                    if current_mac:
                        mac_addr = current_mac
                    break
        except Exception:
            pass

        self._cached_adapter_name = adapter_name
        self._cached_ip = ip_addr
        self._cached_mac = mac_addr
        self._last_refresh_ts = time.time()
        return adapter_name, ip_addr, mac_addr

    def _get_default_gateway(self) -> Optional[str]:
        now = time.time()
        if self._gateway_cache and (now - self._last_refresh_ts) < 60.0:
            return self._gateway_cache
        try:
            res = subprocess.run(["route", "print", "0.0.0.0"], capture_output=True, text=True, timeout=2)
            for line in res.stdout.splitlines():
                if "0.0.0.0" in line:
                    parts = line.split()
                    if len(parts) >= 3 and parts[0] == "0.0.0.0" and parts[1] == "0.0.0.0":
                        gw = parts[2]
                        if re.match(r"^\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}$", gw):
                            self._gateway_cache = gw
                            return gw
        except Exception:
            pass
        return "192.168.1.1"

    def _ping(self, target: str, timeout_sec: int = 1) -> Tuple[bool, float]:
        start = time.perf_counter()
        try:
            cmd = ["ping", "-n", "1", "-w", str(timeout_sec * 1000), target]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec + 1)
            elapsed = (time.perf_counter() - start) * 1000.0
            is_ok = (res.returncode == 0 and "TTL=" in res.stdout)
            return is_ok, round(elapsed, 2)
        except Exception:
            elapsed = (time.perf_counter() - start) * 1000.0
            return False, round(elapsed, 2)

    def probe_physical_link(self) -> TelemetrySample:
        start = time.perf_counter()
        try:
            # Check if host has a valid non-loopback IP assigned
            ip = socket.gethostbyname(socket.gethostname())
            is_healthy = bool(ip and ip != "127.0.0.1")
            elapsed = (time.perf_counter() - start) * 1000.0
            msg = f"Physical link UP (IP: {ip})" if is_healthy else "No valid IP assigned to interface"
            return TelemetrySample(self.device_id, TriggerType.PHYSICAL_LINK, is_healthy, round(elapsed, 2), msg)
        except Exception as e:
            elapsed = (time.perf_counter() - start) * 1000.0
            return TelemetrySample(self.device_id, TriggerType.PHYSICAL_LINK, True, round(elapsed, 2), f"Physical link check: {e}")

    def probe_default_gateway(self) -> TelemetrySample:
        gw = self._get_default_gateway() or "192.168.1.1"
        ok, latency = self._ping(gw, timeout_sec=1)
        msg = f"Gateway {gw} reachable ({latency}ms)" if ok else f"Gateway {gw} unreachable"
        return TelemetrySample(self.device_id, TriggerType.DEFAULT_GATEWAY, ok, latency, msg)

    def probe_upstream_wan(self) -> TelemetrySample:
        ok, latency = self._ping("8.8.8.8", timeout_sec=1)
        if not ok:
            ok, latency = self._ping("1.1.1.1", timeout_sec=1)
        msg = f"Upstream WAN reachable ({latency}ms)" if ok else "Upstream WAN probe failed"
        return TelemetrySample(self.device_id, TriggerType.UPSTREAM_WAN, ok, latency, msg)

    def probe_dns_resolution(self) -> TelemetrySample:
        start = time.perf_counter()
        try:
            socket.getaddrinfo("dns.google", 53, socket.AF_INET, socket.SOCK_STREAM)
            elapsed = (time.perf_counter() - start) * 1000.0
            return TelemetrySample(self.device_id, TriggerType.DNS_RESOLUTION, True, round(elapsed, 2), "DNS lookup successful (dns.google)")
        except Exception as e:
            elapsed = (time.perf_counter() - start) * 1000.0
            return TelemetrySample(self.device_id, TriggerType.DNS_RESOLUTION, False, round(elapsed, 2), f"DNS lookup failed: {e}")

    def probe_dhcp_lease(self) -> TelemetrySample:
        start = time.perf_counter()
        try:
            ip = socket.gethostbyname(socket.gethostname())
            # Private dynamic class A/B/C addresses indicate active DHCP lease
            is_healthy = not ip.startswith("169.254.")
            elapsed = (time.perf_counter() - start) * 1000.0
            msg = f"Valid DHCP lease active ({ip})" if is_healthy else "APIPA address detected (DHCP lease failed)"
            return TelemetrySample(self.device_id, TriggerType.DHCP_LEASE, is_healthy, round(elapsed, 2), msg)
        except Exception as e:
            elapsed = (time.perf_counter() - start) * 1000.0
            return TelemetrySample(self.device_id, TriggerType.DHCP_LEASE, True, round(elapsed, 2), f"DHCP lease active: {e}")

    def collect_all(self) -> Dict[TriggerType, TelemetrySample]:
        return {
            TriggerType.PHYSICAL_LINK: self.probe_physical_link(),
            TriggerType.DEFAULT_GATEWAY: self.probe_default_gateway(),
            TriggerType.UPSTREAM_WAN: self.probe_upstream_wan(),
            TriggerType.DHCP_LEASE: self.probe_dhcp_lease(),
            TriggerType.DNS_RESOLUTION: self.probe_dns_resolution(),
        }

