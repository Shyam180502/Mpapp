import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.core.logging import logger
from app.domain.enums import UserRole
from app.infrastructure.persistence.database import SessionLocal, init_db
from app.infrastructure.persistence.models import (
    AuthAuditLogEntity,
    SystemConfigEntity,
    UserEntity,
)

SESSION_COOKIE_NAME = "noc_session"
SESSION_TTL_SECONDS = 8 * 3600
PBKDF2_ITERATIONS = 120_000


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def hash_password(password: str, salt_hex: Optional[str] = None) -> tuple[str, str]:
    """Derives a salted PBKDF2-SHA256 hash using Python standard library primitives."""
    salt_bytes = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt_bytes,
        PBKDF2_ITERATIONS,
    )
    return salt_bytes.hex(), digest.hex()


def verify_password(password: str, salt_hex: str, expected_hash_hex: str) -> bool:
    _, computed_hex = hash_password(password, salt_hex)
    return hmac.compare_digest(computed_hex, expected_hash_hex)


class AuthService:
    """
    Session Authentication & Role-Based Access Control (RBAC) Service:
    - Stores salted PBKDF2-SHA256 user credentials in SQLite (`users` table).
    - Seeds default NOC_ADMIN and NOC_VIEWER accounts on startup.
    - Signs and verifies stateless HMAC-SHA256 session tokens for HttpOnly cookies.
    - Persists authentication & authorization audit events (`auth_audit_logs` table).
    """

    SECRET_CONFIG_KEY = "auth_signing_secret"

    def __init__(self):
        init_db()
        self._secret_key: str = self._load_or_create_secret()
        self._seed_default_users()

    def _load_or_create_secret(self) -> str:
        env_secret = os.getenv("AUTH_SECRET_KEY")
        if env_secret:
            return env_secret

        session = SessionLocal()
        try:
            entity = session.query(SystemConfigEntity).filter_by(key=self.SECRET_CONFIG_KEY).first()
            if entity and isinstance(entity.value_json, dict) and entity.value_json.get("secret"):
                return str(entity.value_json["secret"])
            generated = secrets.token_hex(32)
            new_entity = SystemConfigEntity(
                key=self.SECRET_CONFIG_KEY,
                value_json={"secret": generated},
            )
            session.add(new_entity)
            session.commit()
            return generated
        except Exception:
            session.rollback()
            return secrets.token_hex(32)
        finally:
            session.close()

    def _seed_default_users(self) -> None:
        default_accounts = [
            (
                "admin",
                "R. Shyamkumar (NOC Lead)",
                UserRole.NOC_ADMIN.value,
                os.getenv("NOC_ADMIN_PASSWORD", "Admin@123"),
            ),
            (
                "operator",
                "NOC Telemetry Viewer",
                UserRole.NOC_VIEWER.value,
                os.getenv("NOC_VIEWER_PASSWORD", "Viewer@123"),
            ),
        ]

        session = SessionLocal()
        try:
            for username, full_name, role, raw_pw in default_accounts:
                existing = session.query(UserEntity).filter_by(username=username).first()
                if not existing:
                    salt_hex, pw_hash = hash_password(raw_pw)
                    session.add(
                        UserEntity(
                            username=username,
                            full_name=full_name,
                            role=role,
                            password_salt=salt_hex,
                            password_hash=pw_hash,
                            is_active=True,
                        )
                    )
            session.commit()
        except Exception as e:
            session.rollback()
            logger.error(f"Failed seeding default NOC users: {e}")
        finally:
            session.close()

    def authenticate(self, username: str, password: str) -> Optional[Dict[str, Any]]:
        clean_user = (username or "").strip().lower()
        if not clean_user or not password:
            self.record_audit_event(clean_user or "anonymous", "", "LOGIN_FAILED", "Missing credentials")
            return None

        session = SessionLocal()
        try:
            user = session.query(UserEntity).filter_by(username=clean_user).first()
            if not user or not user.is_active:
                self.record_audit_event(clean_user, "", "LOGIN_FAILED", "Unknown or inactive account")
                return None

            if not verify_password(password, user.password_salt, user.password_hash):
                self.record_audit_event(clean_user, user.role, "LOGIN_FAILED", "Invalid password")
                return None

            user.last_login_at = utcnow()
            session.commit()

            user_info = {
                "username": user.username,
                "full_name": user.full_name,
                "role": user.role,
                "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
            }
            self.record_audit_event(user.username, user.role, "LOGIN_SUCCESS", "Authenticated via session login")
            return user_info
        except Exception as e:
            session.rollback()
            logger.error(f"Authentication error for {clean_user}: {e}")
            return None
        finally:
            session.close()

    def create_session_token(self, user_info: Dict[str, Any], ttl_seconds: int = SESSION_TTL_SECONDS) -> str:
        payload = {
            "sub": user_info["username"],
            "full_name": user_info["full_name"],
            "role": user_info["role"],
            "exp": int(time.time()) + ttl_seconds,
        }
        raw_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        payload_b64 = base64.urlsafe_b64encode(raw_bytes).decode("ascii").rstrip("=")
        sig = hmac.new(
            self._secret_key.encode("utf-8"),
            payload_b64.encode("ascii"),
            hashlib.sha256,
        ).hexdigest()
        return f"{payload_b64}.{sig}"

    def verify_session_token(self, token: Optional[str]) -> Optional[Dict[str, Any]]:
        if not token or "." not in token:
            return None
        try:
            payload_b64, sig = token.split(".", 1)
            expected_sig = hmac.new(
                self._secret_key.encode("utf-8"),
                payload_b64.encode("ascii"),
                hashlib.sha256,
            ).hexdigest()
            if not hmac.compare_digest(sig, expected_sig):
                return None

            padded = payload_b64 + "=" * (-len(payload_b64) % 4)
            payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
            if int(payload.get("exp", 0)) < int(time.time()):
                return None

            return {
                "username": payload["sub"],
                "full_name": payload.get("full_name", payload["sub"]),
                "role": payload.get("role", UserRole.NOC_VIEWER.value),
                "exp": payload["exp"],
            }
        except Exception:
            return None

    def record_audit_event(self, username: str, role: str, event_type: str, detail: str = "") -> None:
        session = SessionLocal()
        try:
            session.add(
                AuthAuditLogEntity(
                    username=username or "anonymous",
                    role=role or "",
                    event_type=event_type,
                    detail=detail,
                )
            )
            session.commit()
            logger.info(f"Auth audit [{event_type}] user={username} role={role}: {detail}")
        except Exception:
            session.rollback()
        finally:
            session.close()

    def get_audit_logs(self, limit: int = 50) -> List[Dict[str, Any]]:
        session = SessionLocal()
        try:
            rows = (
                session.query(AuthAuditLogEntity)
                .order_by(AuthAuditLogEntity.id.desc())
                .limit(limit)
                .all()
            )
            return [
                {
                    "id": r.id,
                    "username": r.username,
                    "role": r.role,
                    "event_type": r.event_type,
                    "detail": r.detail,
                    "timestamp": r.timestamp.isoformat() if r.timestamp else None,
                }
                for r in rows
            ]
        finally:
            session.close()


auth_service = AuthService()

