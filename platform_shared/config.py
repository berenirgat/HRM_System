"""Centralized configuration for HRM_System services and prototype deployment."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("HRM_DATA_DIR", str(BASE_DIR / "data")))


@dataclass(frozen=True)
class Settings:
    product_name: str = "Nexus HRM"
    environment: str = os.getenv("HRM_ENV", "prototype")
    jwt_secret: str = os.getenv("HRM_JWT_SECRET", "nexushrm-dev-jwt-secret-change-in-prod-32bytes")
    jwt_algorithm: str = "HS256"
    jwt_ttl_seconds: int = int(os.getenv("HRM_JWT_TTL_SECONDS", "3600"))
    mfa_challenge_ttl_seconds: int = int(os.getenv("HRM_MFA_CHALLENGE_TTL", "300"))
    # 32-byte hex-encoded AES-256 key for prototype field-level encryption (SEC-05/06)
    encryption_key_hex: str = os.getenv(
        "HRM_ENCRYPTION_KEY_HEX",
        "00112233445566778899aabbccddeeff00112233445566778899aabbccddeeff",
    )
    identity_db_url: str = os.getenv(
        "HRM_IDENTITY_DB_URL", f"sqlite:///{(DATA_DIR / 'identity.db').as_posix()}"
    )
    core_hr_db_url: str = os.getenv(
        "HRM_CORE_HR_DB_URL", f"sqlite:///{(DATA_DIR / 'core_hr.db').as_posix()}"
    )
    talent_db_url: str = os.getenv(
        "HRM_TALENT_DB_URL", f"sqlite:///{(DATA_DIR / 'talent.db').as_posix()}"
    )
    analytics_db_url: str = os.getenv(
        "HRM_ANALYTICS_DB_URL", f"sqlite:///{(DATA_DIR / 'analytics.db').as_posix()}"
    )
    ai_workflow_db_url: str = os.getenv(
        "HRM_AI_WORKFLOW_DB_URL", f"sqlite:///{(DATA_DIR / 'ai_workflow.db').as_posix()}"
    )
    audit_log_path: str = os.getenv(
        "HRM_AUDIT_LOG_PATH", str(DATA_DIR / "audit_log.jsonl")
    )
    identity_service_url: str = os.getenv("HRM_IDENTITY_URL", "http://127.0.0.1:8001")
    core_hr_service_url: str = os.getenv("HRM_CORE_HR_URL", "http://127.0.0.1:8002")
    talent_service_url: str = os.getenv("HRM_TALENT_URL", "http://127.0.0.1:8003")
    analytics_service_url: str = os.getenv("HRM_ANALYTICS_URL", "http://127.0.0.1:8004")
    ai_workflow_service_url: str = os.getenv("HRM_AI_WORKFLOW_URL", "http://127.0.0.1:8005")
    # PRI: aggregated analytics never reveal a segment smaller than this many employees (k-anonymity threshold)
    analytics_min_group_size: int = int(os.getenv("HRM_ANALYTICS_MIN_GROUP_SIZE", "5"))
    rate_limit_requests: int = int(os.getenv("HRM_RATE_LIMIT_REQUESTS", "120"))
    rate_limit_window_seconds: int = int(os.getenv("HRM_RATE_LIMIT_WINDOW_SECONDS", "60"))
    cache_ttl_seconds: int = int(os.getenv("HRM_CACHE_TTL_SECONDS", "30"))
    retention_years_payroll: int = int(os.getenv("HRM_RETENTION_YEARS_PAYROLL", "10"))


def get_settings() -> Settings:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return Settings()

