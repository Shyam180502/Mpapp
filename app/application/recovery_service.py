import socket
import subprocess
import time
import uuid
from datetime import datetime, timezone
from typing import Dict, Optional, Tuple

from app.core.config import settings
from app.core.logging import logger
from app.domain.enums import IncidentStatus, RecoveryStatus, TriggerType
from app.domain.models import Incident, RecoveryAttempt


def utcnow():
    return datetime.now(timezone.utc)


class RecoveryService:
    """
    Policy-Driven Self-Healing Recovery Engine (FR-REC-001 to FR-REC-006):
    - Selects remediation policy based on fault trigger.
    - Enforces cool-down timer between recovery attempts.
    - Enforces bounded retries (stops and escalates when limit is exhausted).
    - Supports both SAFE SANDBOX simulation (for simulated fleet) and safe,
      non-destructive real network remediation + re-probe (for Home Wi-Fi / LAN).
    """

    def __init__(self):
        # Maps (device_id, trigger_type) -> last_attempt_time (timestamp float)
        self.last_attempt_time: Dict[Tuple[str, TriggerType], float] = {}
        # Maps (device_id, trigger_type) -> current_attempt_count (int)
        self.retry_counters: Dict[Tuple[str, TriggerType], int] = {}
        self.history: list[RecoveryAttempt] = []

    def execute_recovery(
        self,
        incident: Incident,
        device_id: str,
        device_mode: str = "SIMULATED",
        target_ip: Optional[str] = None,
    ) -> RecoveryAttempt:
        trigger = incident.trigger_type
        policy_cfg = settings.recovery_policies.get(trigger.value, {})
        action_name = policy_cfg.get("action_name", f"remediate_{trigger.value.lower()}")
        max_retries = policy_cfg.get("max_retries", 3)
        cooldown_sec = policy_cfg.get("cooldown_seconds", 15)

        key = (device_id, trigger)
        now_ts = time.time()
        current_attempts = self.retry_counters.get(key, 0)
        last_time = self.last_attempt_time.get(key, 0.0)

        attempt_id = f"REC-{uuid.uuid4().hex[:8].upper()}"

        # 1. Check Cooldown
        if (now_ts - last_time) < cooldown_sec and current_attempts > 0:
            remaining = int(cooldown_sec - (now_ts - last_time))
            attempt = RecoveryAttempt(
                id=attempt_id,
                incident_id=incident.id,
                device_id=device_id,
                trigger_type=trigger,
                action_name=action_name,
                attempt_number=current_attempts,
                max_retries=max_retries,
                status=RecoveryStatus.SKIPPED_COOLDOWN,
                executed_at=utcnow(),
                output_message=f"Action held in cooldown. {remaining}s remaining before next attempt allowed.",
                is_simulated=(device_mode == "SIMULATED"),
            )
            self.history.append(attempt)
            return attempt

        # 2. Check Bounded Retry Exhaustion -> Escalate
        if current_attempts >= max_retries:
            attempt = RecoveryAttempt(
                id=attempt_id,
                incident_id=incident.id,
                device_id=device_id,
                trigger_type=trigger,
                action_name=action_name,
                attempt_number=current_attempts,
                max_retries=max_retries,
                status=RecoveryStatus.ESCALATED,
                executed_at=utcnow(),
                output_message=f"Recovery retry budget ({max_retries} attempts) exhausted. Incident escalated to NOC engineer.",
                is_simulated=(device_mode == "SIMULATED"),
            )
            incident.status = IncidentStatus.ESCALATED
            self.history.append(attempt)
            return attempt

        # 3. Execute Bounded Remediation
        current_attempts += 1
        self.retry_counters[key] = current_attempts
        self.last_attempt_time[key] = now_ts

        if device_mode in ("REAL_HOST", "REAL_LAN"):
            out_msg, is_sim = self._execute_real_safe_remediation(
                device_id=device_id,
                trigger=trigger,
                action_name=action_name,
                target_ip=target_ip,
                attempt_num=current_attempts,
                max_retries=max_retries,
            )
        else:
            sim_action = policy_cfg.get("simulated_action", action_name)
            desc = policy_cfg.get("description", "Automated recovery action")
            out_msg = f"[SAFE SANDBOX] Executed '{sim_action}' for {device_id} ({desc}). Attempt {current_attempts}/{max_retries}."
            is_sim = True

        logger.info(f"Recovery executed: {out_msg}")

        attempt = RecoveryAttempt(
            id=attempt_id,
            incident_id=incident.id,
            device_id=device_id,
            trigger_type=trigger,
            action_name=action_name,
            attempt_number=current_attempts,
            max_retries=max_retries,
            status=RecoveryStatus.SUCCESS,
            executed_at=utcnow(),
            output_message=out_msg,
            is_simulated=is_sim,
        )
        self.history.append(attempt)
        return attempt

    def _execute_real_safe_remediation(
        self,
        device_id: str,
        trigger: TriggerType,
        action_name: str,
        target_ip: Optional[str],
        attempt_num: int,
        max_retries: int,
    ) -> Tuple[str, bool]:
        """
        Executes safe, non-destructive Windows diagnostic/recovery steps for real
        Home Wi-Fi / LAN devices and immediately re-probes reachability.
        """
        steps_taken = []
        probe_result = "re-probe pending"

        try:
            if trigger in (TriggerType.DNS_RESOLUTION, TriggerType.DEFAULT_GATEWAY, TriggerType.UPSTREAM_WAN, TriggerType.DHCP_LEASE):
                res = subprocess.run(["ipconfig", "/flushdns"], capture_output=True, text=True, timeout=3)
                steps_taken.append("ipconfig /flushdns" + (" OK" if res.returncode == 0 else " failed"))
        except Exception as e:
            steps_taken.append(f"flushdns err: {e}")

        if trigger == TriggerType.DNS_RESOLUTION:
            try:
                socket.getaddrinfo("dns.google", 53, socket.AF_INET, socket.SOCK_STREAM)
                probe_result = "DNS resolution restored"
            except Exception as e:
                probe_result = f"DNS still failing ({e})"
        elif target_ip:
            try:
                subprocess.run(["arp", "-a", target_ip], capture_output=True, text=True, timeout=2)
                steps_taken.append(f"arp lookup {target_ip}")
                ping_res = subprocess.run(["ping", "-n", "2", "-w", "800", target_ip], capture_output=True, text=True, timeout=4)
                if ping_res.returncode == 0 and "TTL=" in ping_res.stdout:
                    probe_result = f"Host {target_ip} responded to recovery re-probe (UP)"
                else:
                    probe_result = f"Host {target_ip} still unreachable after recovery attempt"
            except Exception as e:
                probe_result = f"Re-probe error: {e}"

        step_str = "; ".join(steps_taken) if steps_taken else action_name
        msg = (
            f"[REAL HOST/LAN] Attempt {attempt_num}/{max_retries} ({step_str}) for {device_id}: {probe_result}."
        )
        return msg, False

    def reset_counters_for_device(self, device_id: str, trigger: TriggerType):
        key = (device_id, trigger)
        self.retry_counters.pop(key, None)
        self.last_attempt_time.pop(key, None)
