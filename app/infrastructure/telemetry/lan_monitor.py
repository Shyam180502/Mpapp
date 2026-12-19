import ipaddress
import re
import socket
import subprocess
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List, Optional, Tuple

from app.core.logging import logger
from app.domain.enums import DeviceRole, MonitoringMode, TriggerType
from app.domain.models import Device, TelemetrySample
from app.infrastructure.persistence.database import SessionLocal, init_db
from app.infrastructure.persistence.models import DeviceEntity, SystemConfigEntity


class RealLanDeviceMonitor:
    """
    Real-Time Home Wi-Fi / LAN Device Discovery & Probing Engine:
    - Discovers live hosts on the local Wi-Fi /24 subnet using ARP + fast concurrent ICMP ping.
    - Persists registered real LAN devices in SQLite (`devices` table, mode='REAL_LAN').
    - Probes every enabled real LAN device concurrently each monitoring cycle so real
      devices (phones, smart TVs, routers, laptops, printers) reflect live UP/DOWN state.
    """

    AUTO_DISCOVER_KEY = "lan_auto_discover"
    MAX_AUTO_DEVICES = 25

    def __init__(self, host_collector=None):
        init_db()
        self.host_collector = host_collector
        self.devices: Dict[str, Device] = {}
        self.last_auto_discover_ts: float = 0.0
        self.last_auto_discover_iso: Optional[str] = None
        self.last_discovered_count: int = 0
        self.auto_discover_config: Dict[str, Any] = self._load_auto_discover_config()
        self._load_persisted_devices()

    def _load_auto_discover_config(self) -> Dict[str, Any]:
        default_cfg = {"enabled": False, "interval_seconds": 30}
        session = SessionLocal()
        try:
            row = session.query(SystemConfigEntity).filter_by(key=self.AUTO_DISCOVER_KEY).first()
            if row and isinstance(row.value_json, dict):
                return {**default_cfg, **row.value_json}
        except Exception:
            pass
        finally:
            session.close()
        return default_cfg

    def get_auto_discover_config(self) -> Dict[str, Any]:
        return {
            "enabled": bool(self.auto_discover_config.get("enabled", False)),
            "interval_seconds": int(self.auto_discover_config.get("interval_seconds", 30)),
            "last_scan_at": self.last_auto_discover_iso,
            "last_found_count": self.last_discovered_count,
            "registered_count": len(self.devices),
        }

    def set_auto_discover_config(self, enabled: bool, interval_seconds: Optional[int] = None) -> Dict[str, Any]:
        cfg = dict(self.auto_discover_config)
        cfg["enabled"] = bool(enabled)
        if interval_seconds is not None:
            cfg["interval_seconds"] = max(15, min(300, int(interval_seconds)))
        session = SessionLocal()
        try:
            row = session.query(SystemConfigEntity).filter_by(key=self.AUTO_DISCOVER_KEY).first()
            if row:
                row.value_json = cfg
            else:
                session.add(SystemConfigEntity(key=self.AUTO_DISCOVER_KEY, value_json=cfg))
            session.commit()
            self.auto_discover_config = cfg
        except Exception as e:
            session.rollback()
            logger.error(f"Failed saving auto-discover config: {e}")
        finally:
            session.close()
        return self.get_auto_discover_config()

    def update_device_ip(self, device_id: str, new_ip: str) -> Optional[Device]:
        dev = self.devices.get(device_id)
        if not dev:
            return None
        dev.ip_address = new_ip
        dev.metadata["asset_code"] = f"AST-LAN-{new_ip.split('.')[-1]}"
        self._persist_device(dev)
        return dev

    def _load_persisted_devices(self) -> None:
        session = SessionLocal()
        try:
            rows = session.query(DeviceEntity).filter_by(mode=MonitoringMode.REAL_LAN.value).all()
            for row in rows:
                try:
                    role_enum = DeviceRole[row.role] if row.role in DeviceRole.__members__ else DeviceRole.HOST
                except Exception:
                    role_enum = DeviceRole.HOST
                self.devices[row.id] = Device(
                    id=row.id,
                    name=row.name,
                    ip_address=row.ip_address,
                    mac_address=row.mac_address or "00:00:00:00:00:00",
                    vlan_id=row.vlan_id,
                    mode=MonitoringMode.REAL_LAN,
                    role=role_enum,
                    is_enabled=bool(row.is_enabled),
                    metadata=dict(row.metadata_json or {}),
                )
        except Exception as e:
            logger.error(f"Failed loading persisted REAL_LAN devices: {e}")
        finally:
            session.close()

    def register_device(
        self,
        name: str,
        ip_address: str,
        mac_address: str = "00:00:00:00:00:00",
        role: str = "HOST",
        port: Optional[int] = None,
        asset_code: Optional[str] = None,
    ) -> Device:
        clean_ip = ip_address.strip()
        clean_name = name.strip() or clean_ip
        safe_slug = re.sub(r"[^a-z0-9]+", "-", clean_ip.lower()).strip("-")
        dev_id = f"lan-{safe_slug}"

        # Avoid collisions if user re-adds or customizes
        if dev_id in self.devices and self.devices[dev_id].ip_address != clean_ip:
            dev_id = f"lan-{uuid.uuid4().hex[:6]}"

        role_enum = DeviceRole[role] if role in DeviceRole.__members__ else DeviceRole.HOST
        meta: Dict[str, Any] = {
            "asset_code": asset_code or f"AST-LAN-{clean_ip.split('.')[-1]}",
        }
        if port:
            meta["tcp_port"] = int(port)

        dev = Device(
            id=dev_id,
            name=clean_name,
            ip_address=clean_ip,
            mac_address=(mac_address or "00:00:00:00:00:00").upper(),
            vlan_id=1,
            mode=MonitoringMode.REAL_LAN,
            role=role_enum,
            is_enabled=True,
            metadata=meta,
        )
        self.devices[dev.id] = dev
        self._persist_device(dev)
        return dev

    def rename_device(self, device_id: str, new_name: str, new_role: Optional[str] = None) -> Optional[Device]:
        dev = self.devices.get(device_id)
        if not dev:
            return None
        clean_name = (new_name or "").strip()
        if clean_name:
            dev.name = clean_name
            dev.metadata["custom_name"] = clean_name
        if new_role and new_role.upper() in DeviceRole.__members__:
            dev.role = DeviceRole[new_role.upper()]
        self._persist_device(dev)
        return dev

    def _persist_device(self, dev: Device) -> None:
        session = SessionLocal()
        try:
            existing = session.query(DeviceEntity).filter_by(id=dev.id).first()
            if existing:
                existing.name = dev.name
                existing.ip_address = dev.ip_address
                existing.mac_address = dev.mac_address
                existing.vlan_id = dev.vlan_id
                existing.mode = dev.mode.value
                existing.role = dev.role.value
                existing.is_enabled = dev.is_enabled
                existing.metadata_json = dev.metadata
            else:
                session.add(
                    DeviceEntity(
                        id=dev.id,
                        name=dev.name,
                        ip_address=dev.ip_address,
                        mac_address=dev.mac_address,
                        vlan_id=dev.vlan_id,
                        mode=dev.mode.value,
                        role=dev.role.value,
                        is_enabled=dev.is_enabled,
                        metadata_json=dev.metadata,
                    )
                )
            session.commit()
        except Exception as e:
            session.rollback()
            logger.error(f"Failed persisting REAL_LAN device {dev.id}: {e}")
        finally:
            session.close()

    def remove_device(self, device_id: str) -> bool:
        if device_id not in self.devices:
            return False
        self.devices.pop(device_id, None)
        session = SessionLocal()
        try:
            entity = session.query(DeviceEntity).filter_by(id=device_id).first()
            if entity:
                session.delete(entity)
                session.commit()
        except Exception:
            session.rollback()
        finally:
            session.close()
        return True

    def _get_local_subnet_and_gateway(self) -> Tuple[str, str]:
        local_ip = "192.168.1.100"
        gw_ip = "192.168.1.1"
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            local_ip = s.getsockname()[0]
            s.close()
        except Exception:
            try:
                local_ip = socket.gethostbyname(socket.gethostname())
            except Exception:
                pass

        if self.host_collector:
            gw_ip = self.host_collector._get_default_gateway() or gw_ip
        return local_ip, gw_ip

    @staticmethod
    def _ping_once(ip: str, timeout_ms: int = 500, count: int = 1) -> Tuple[bool, float]:
        start = time.perf_counter()
        try:
            cmd = ["ping", "-n", str(max(1, int(count))), "-w", str(timeout_ms), ip]
            timeout_s = max(1.5, (timeout_ms / 1000.0) * max(1, int(count)) + 1.0)
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )
            elapsed = round((time.perf_counter() - start) * 1000.0, 2)
            ok = (res.returncode == 0 and "TTL=" in res.stdout)
            return ok, elapsed
        except Exception:
            elapsed = round((time.perf_counter() - start) * 1000.0, 2)
            return False, elapsed

    @staticmethod
    def _get_neighbor_states() -> Dict[str, Tuple[str, str]]:
        """
        Reads Windows IPv4 neighbor cache (`netsh interface ipv4 show neighbors`)
        to distinguish idle Wi-Fi devices (Reachable/Delay at Layer 2 even when
        ICMP ping sleeps or is blocked) from disconnected ones (Unreachable/Probe).
        Returns {ip: (MAC_UPPER, state_lower)}.
        """
        states: Dict[str, Tuple[str, str]] = {}
        try:
            res = subprocess.run(
                ["netsh", "interface", "ipv4", "show", "neighbors"],
                capture_output=True,
                text=True,
                timeout=3,
            )
            for line in res.stdout.splitlines():
                m = re.search(
                    r"^\s*(\d{1,3}(?:\.\d{1,3}){3})\s+([0-9a-fA-F]{2}(?:-[0-9a-fA-F]{2}){5})\s+(\w+)",
                    line,
                )
                if m:
                    ip_addr, mac_raw, state_raw = m.groups()
                    states[ip_addr] = (mac_raw.replace("-", ":").upper(), state_raw.lower())
        except Exception:
            pass
        return states

    @staticmethod
    def _parse_arp_table() -> Dict[str, str]:
        macs: Dict[str, str] = {}
        try:
            res = subprocess.run(["arp", "-a"], capture_output=True, text=True, timeout=3)
            for line in res.stdout.splitlines():
                m = re.search(r"(\d{1,3}(?:\.\d{1,3}){3})\s+([0-9a-fA-F]{2}(?:-[0-9a-fA-F]{2}){5})\s+(\w+)", line)
                if m:
                    ip_addr, mac_raw, entry_type = m.groups()
                    if entry_type.lower() in ("dynamic", "static"):
                        macs[ip_addr] = mac_raw.replace("-", ":").upper()
        except Exception:
            pass
        return macs

    def discover_home_wifi_devices(self, quick_sweep: bool = True) -> List[Dict[str, Any]]:
        """
        Scans the local Home Wi-Fi /24 subnet using concurrent ICMP probes + ARP table
        + reverse DNS to find live connected devices (router, phones, TVs, laptops, printers).
        """
        local_ip, gw_ip = self._get_local_subnet_and_gateway()
        arp_before = self._parse_arp_table()

        candidates: List[str] = []
        try:
            net = ipaddress.ip_network(f"{local_ip}/24", strict=False)
            all_hosts = [str(ip) for ip in net.hosts()]
            if quick_sweep:
                # Probe common DHCP ranges + ARP entries + gateway quickly
                priority = set(arp_before.keys()) | {gw_ip, local_ip}
                for host in all_hosts:
                    last_octet = int(host.split(".")[-1])
                    if last_octet <= 60 or 100 <= last_octet <= 160 or host in priority:
                        candidates.append(host)
            else:
                candidates = all_hosts
        except Exception:
            candidates = list(set(arp_before.keys()) | {gw_ip, local_ip})

        live_ips: Dict[str, float] = {}
        with ThreadPoolExecutor(max_workers=40) as pool:
            futures = {pool.submit(self._ping_once, ip, 350): ip for ip in candidates}
            for fut in as_completed(futures):
                ip = futures[fut]
                try:
                    ok, lat = fut.result()
                    if ok:
                        live_ips[ip] = lat
                except Exception:
                    pass

        # Refresh ARP after pings to capture freshly resolved MAC addresses
        arp_after = self._parse_arp_table()
        registered_ips = {d.ip_address for d in self.devices.values()}

        discovered: List[Dict[str, Any]] = []
        for ip in sorted(live_ips.keys(), key=lambda x: tuple(int(p) for p in x.split("."))):
            if ip == local_ip:
                continue
            mac = arp_after.get(ip, "00:00:00:00:00:00")
            if mac == "FF:FF:FF:FF:FF:FF":
                continue

            hostname = ip
            try:
                resolved = socket.getfqdn(ip)
                if resolved and resolved != ip:
                    hostname = resolved.split(".")[0]
            except Exception:
                pass

            is_gw = (ip == gw_ip)
            suggested_name = f"Home-Router ({ip})" if is_gw else (hostname if hostname != ip else f"WiFi-Device-{ip.split('.')[-1]}")
            discovered.append({
                "ip_address": ip,
                "mac_address": mac,
                "hostname": suggested_name,
                "role": "GATEWAY" if is_gw else "HOST",
                "latency_ms": live_ips[ip],
                "is_gateway": is_gw,
                "already_registered": ip in registered_ips,
            })
        return discovered

    def discover_arp_neighbors(self) -> List[Dict[str, Any]]:
        """
        Fast lightweight background neighbor scan using ARP table + gateway ping.
        Returns valid unicast LAN hosts in the active /24 subnet.
        """
        local_ip, gw_ip = self._get_local_subnet_and_gateway()
        # Keep gateway entry warm in ARP cache
        self._ping_once(gw_ip, timeout_ms=300)
        arp_map = self._parse_arp_table()

        try:
            subnet = ipaddress.ip_network(f"{local_ip}/24", strict=False)
            broadcast_ip = str(subnet.broadcast_address)
        except Exception:
            subnet = None
            broadcast_ip = ""

        neighbors: List[Dict[str, Any]] = []
        for ip, mac in sorted(arp_map.items(), key=lambda kv: tuple(int(p) for p in kv[0].split("."))):
            if ip == local_ip or ip == broadcast_ip:
                continue
            if mac == "FF:FF:FF:FF:FF:FF":
                continue
            try:
                ip_obj = ipaddress.ip_address(ip)
                if ip_obj.is_multicast or ip_obj.is_loopback or ip_obj.is_link_local:
                    continue
                if subnet and ip_obj not in subnet:
                    continue
            except Exception:
                continue

            hostname = ip
            try:
                resolved = socket.getfqdn(ip)
                if resolved and resolved != ip:
                    hostname = resolved.split(".")[0]
            except Exception:
                pass

            is_gw = (ip == gw_ip)
            suggested_name = f"Home-Router ({ip})" if is_gw else (hostname if hostname != ip else f"WiFi-Device-{ip.split('.')[-1]}")
            neighbors.append({
                "ip_address": ip,
                "mac_address": mac,
                "hostname": suggested_name,
                "role": "GATEWAY" if is_gw else "HOST",
                "is_gateway": is_gw,
            })
        return neighbors

    def _probe_single_device(self, dev: Device, gw_ip: str) -> Dict[TriggerType, TelemetrySample]:
        # 1. Device Network Reachability (2-packet wake-up ICMP Ping + optional TCP port check)
        ping_ok, ping_ms = self._ping_once(dev.ip_address, timeout_ms=1000, count=2)
        tcp_port = dev.metadata.get("tcp_port")
        port_failed = False
        port_msg = ""
        if ping_ok and tcp_port:
            try:
                with socket.create_connection((dev.ip_address, int(tcp_port)), timeout=1.0):
                    port_msg = f" + TCP/{tcp_port} open"
            except Exception as e:
                ping_ok = False
                port_failed = True
                port_msg = f" (TCP/{tcp_port} closed: {e})"

        phys_msg = (
            f"Device {dev.ip_address} reachable ({ping_ms}ms){port_msg}"
            if ping_ok
            else f"Device {dev.ip_address} unreachable / offline{port_msg}"
        )
        phys_sample = TelemetrySample(dev.id, TriggerType.PHYSICAL_LINK, ping_ok, ping_ms, phys_msg)
        if port_failed:
            # Preserve marker so ARP fallback does not mask an explicit TCP port failure
            phys_sample.message = phys_msg

        # 2. Gateway reachability
        if dev.ip_address == gw_ip:
            gw_ok, gw_ms = ping_ok, ping_ms
        else:
            gw_ok, gw_ms = self._ping_once(gw_ip, timeout_ms=700)
        gw_sample = TelemetrySample(
            dev.id,
            TriggerType.DEFAULT_GATEWAY,
            gw_ok,
            gw_ms,
            f"Gateway {gw_ip} reachable ({gw_ms}ms)" if gw_ok else f"Gateway {gw_ip} unreachable",
        )

        # 3. Upstream WAN (only flagged if gateway is up; keeps LAN outage separate from WAN)
        wan_ok = True
        wan_ms = ping_ms
        wan_msg = "Upstream path via Home Wi-Fi gateway OK"
        if not ping_ok and dev.ip_address == gw_ip:
            wan_ok = False
            wan_msg = "Upstream WAN unreachable (gateway down)"
        wan_sample = TelemetrySample(dev.id, TriggerType.UPSTREAM_WAN, wan_ok, wan_ms, wan_msg)

        # 4. DHCP / IP Assignment check (valid IPv4 assigned)
        dhcp_ok = not dev.ip_address.startswith("169.254.")
        dhcp_sample = TelemetrySample(
            dev.id,
            TriggerType.DHCP_LEASE,
            dhcp_ok,
            1.0,
            f"Static/DHCP IP active ({dev.ip_address})" if dhcp_ok else "Invalid APIPA IP",
        )

        # 5. DNS Resolution check
        dns_start = time.perf_counter()
        try:
            socket.getaddrinfo("dns.google", 53, socket.AF_INET, socket.SOCK_STREAM)
            dns_ms = round((time.perf_counter() - dns_start) * 1000.0, 2)
            dns_sample = TelemetrySample(dev.id, TriggerType.DNS_RESOLUTION, True, dns_ms, "DNS lookup OK")
        except Exception as e:
            dns_ms = round((time.perf_counter() - dns_start) * 1000.0, 2)
            dns_sample = TelemetrySample(dev.id, TriggerType.DNS_RESOLUTION, False, dns_ms, f"DNS lookup failed: {e}")

        return {
            TriggerType.PHYSICAL_LINK: phys_sample,
            TriggerType.DEFAULT_GATEWAY: gw_sample,
            TriggerType.UPSTREAM_WAN: wan_sample,
            TriggerType.DHCP_LEASE: dhcp_sample,
            TriggerType.DNS_RESOLUTION: dns_sample,
        }

    def collect_all(self) -> Dict[str, Dict[TriggerType, TelemetrySample]]:
        enabled_devs = [d for d in self.devices.values() if d.is_enabled]
        if not enabled_devs:
            return {}

        _, gw_ip = self._get_local_subnet_and_gateway()
        results: Dict[str, Dict[TriggerType, TelemetrySample]] = {}
        with ThreadPoolExecutor(max_workers=min(16, len(enabled_devs))) as pool:
            futures = {pool.submit(self._probe_single_device, dev, gw_ip): dev.id for dev in enabled_devs}
            for fut in as_completed(futures):
                d_id = futures[fut]
                try:
                    results[d_id] = fut.result()
                except Exception as e:
                    logger.error(f"Failed probing real LAN device {d_id}: {e}")

        # Layer-2 ARP/neighbor fallback for idle Wi-Fi devices (screen off / ICMP filtered)
        neighbor_states = self._get_neighbor_states()
        if neighbor_states:
            neighbor_by_mac: Dict[str, Tuple[str, str]] = {}
            for ip_addr, (mac_addr, n_state) in neighbor_states.items():
                if n_state in ("reachable", "delay"):
                    neighbor_by_mac[mac_addr] = (ip_addr, n_state)

            for dev in enabled_devs:
                samples = results.get(dev.id)
                if not samples:
                    continue
                phys = samples.get(TriggerType.PHYSICAL_LINK)
                if not phys or phys.is_healthy:
                    continue
                if "TCP/" in (phys.message or "") and "closed:" in (phys.message or ""):
                    continue

                stored_mac = (dev.mac_address or "00:00:00:00:00:00").upper()
                ip_entry = neighbor_states.get(dev.ip_address)
                if ip_entry and ip_entry[1] in ("reachable", "delay"):
                    arp_mac, arp_state = ip_entry
                    if stored_mac == "00:00:00:00:00:00" or arp_mac == stored_mac:
                        phys.is_healthy = True
                        phys.message = f"Device {dev.ip_address} online via Wi-Fi ARP ({arp_state.capitalize()}; ICMP idle/filtered)"
                        if dev.ip_address == gw_ip:
                            gw_s = samples.get(TriggerType.DEFAULT_GATEWAY)
                            wan_s = samples.get(TriggerType.UPSTREAM_WAN)
                            if gw_s:
                                gw_s.is_healthy = True
                                gw_s.message = f"Gateway {gw_ip} reachable via Wi-Fi ARP ({arp_state.capitalize()})"
                            if wan_s:
                                wan_s.is_healthy = True
                                wan_s.message = "Upstream path via Home Wi-Fi gateway OK"
                        continue

                if stored_mac != "00:00:00:00:00:00" and stored_mac in neighbor_by_mac:
                    new_ip, arp_state = neighbor_by_mac[stored_mac]
                    phys.is_healthy = True
                    phys.message = f"Device online via Wi-Fi ARP at {new_ip} ({arp_state.capitalize()}; DHCP IP updated from {dev.ip_address})"

        return results

