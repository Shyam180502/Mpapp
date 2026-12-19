from typing import Dict, Any
from app.infrastructure.persistence.database import SessionLocal, init_db
from app.infrastructure.persistence.models import SystemConfigEntity

DEFAULT_THEME_CONFIG: Dict[str, Any] = {
    "preset_name": "Navy NOC (Default)",
    "mode": "dark",
    "primary_color": "#3B82F6",       # Electric Blue
    "accent_color": "#8B5CF6",        # Royal Violet
    "bg_color": "#0B0F19",            # Deep Obsidian
    "card_color": "#131B2E",          # Midnight Navy
    "border_color": "#232E4A",        # Slate Border
    "text_color": "#E2E8F0",          # High Contrast Light Slate
    "font_family": "Plus Jakarta Sans",
    "density": "comfortable",         # compact | comfortable
    "border_radius": "8px"
}

class ThemeService:
    """
    Manages persistent server-side UI theme configuration.
    Allows dynamic custom colors and enterprise presets.
    """
    CONFIG_KEY = "ui_theme"

    def __init__(self):
        init_db()
        self._cached_config: Dict[str, Any] = self._load_or_create_default()

    def _load_or_create_default(self) -> Dict[str, Any]:
        session = SessionLocal()
        try:
            entity = session.query(SystemConfigEntity).filter_by(key=self.CONFIG_KEY).first()
            if entity and isinstance(entity.value_json, dict):
                merged = {**DEFAULT_THEME_CONFIG, **entity.value_json}
                return merged
            else:
                new_entity = SystemConfigEntity(key=self.CONFIG_KEY, value_json=DEFAULT_THEME_CONFIG)
                session.add(new_entity)
                session.commit()
                return dict(DEFAULT_THEME_CONFIG)
        except Exception:
            return dict(DEFAULT_THEME_CONFIG)
        finally:
            session.close()

    def get_theme(self) -> Dict[str, Any]:
        return dict(self._cached_config)

    def update_theme(self, new_config: Dict[str, Any]) -> Dict[str, Any]:
        session = SessionLocal()
        try:
            merged = {**self._cached_config, **new_config}
            entity = session.query(SystemConfigEntity).filter_by(key=self.CONFIG_KEY).first()
            if not entity:
                entity = SystemConfigEntity(key=self.CONFIG_KEY, value_json=merged)
                session.add(entity)
            else:
                entity.value_json = merged
            session.commit()
            self._cached_config = merged
            return merged
        except Exception as e:
            session.rollback()
            self._cached_config.update(new_config)
            return self._cached_config
        finally:
            session.close()

theme_service = ThemeService()

