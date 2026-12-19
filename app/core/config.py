import os
import yaml
from pathlib import Path
from typing import Dict, Any, Optional

DEFAULT_POLICIES_PATH = Path(__file__).resolve().parent.parent.parent / "config" / "policies.yaml"

class Settings:
    def __init__(self, config_path: Optional[Path] = None):
        self.config_path = config_path or DEFAULT_POLICIES_PATH
        self.data: Dict[str, Any] = self._load_config()

        # System
        sys_cfg = self.data.get("system", {})
        self.system_name: str = sys_cfg.get("name", "Real-time Network Monitoring System")
        self.version: str = sys_cfg.get("version", "1.1.0")
        self.monitoring_interval: int = sys_cfg.get("monitoring_interval_seconds", 5)
        self.probe_timeout: float = float(sys_cfg.get("probe_timeout_seconds", 2.0))
        self.include_simulated_fleet: bool = bool(sys_cfg.get("include_simulated_fleet", False))

        # Hysteresis
        h_cfg = self.data.get("hysteresis", {})
        self.failures_to_confirm: int = int(h_cfg.get("failures_to_confirm", 3))
        self.healthy_to_resolve: int = int(h_cfg.get("healthy_to_resolve", 2))

        # Recovery policies
        self.recovery_policies: Dict[str, Any] = self.data.get("recovery_policies", {})

        # Alerting
        self.alerting: Dict[str, Any] = self.data.get("alerting", {})

        # Patch baseline
        self.patch_baseline: Dict[str, Any] = self.data.get("patch_baseline", {})

        # Database
        self.database_url: str = os.getenv("DATABASE_URL", "sqlite:///./network_monitor.db")

    def _load_config(self) -> Dict[str, Any]:
        if self.config_path.exists():
            with open(self.config_path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f) or {}
        return {}

settings = Settings()

