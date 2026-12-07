"""Append-only hash-chained audit logging for security-sensitive operations (SEC-07)."""

from __future__ import annotations

import hashlib
import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from platform_shared.config import get_settings
from platform_shared.logging_utils import mask_dict


class AuditLogger:
    """Thread-safe append-only JSONL audit trail with SHA-256 hash chaining."""

    def __init__(self, log_path: str | None = None) -> None:
        self.path = Path(log_path or get_settings().audit_log_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _get_last_hash(self) -> str:
        if not self.path.exists():
            return "GENESIS"
        last_line = ""
        with self.path.open("r", encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    last_line = line.strip()
        if not last_line:
            return "GENESIS"
        try:
            return json.loads(last_line).get("entry_hash", "GENESIS")
        except json.JSONDecodeError:
            return "GENESIS"

    def record(
        self,
        *,
        actor_id: str,
        actor_role: str,
        service: str,
        action: str,
        resource: str,
        outcome: str = "SUCCESS",
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            prev_hash = self._get_last_hash()
            entry_body = {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "actor_id": actor_id,
                "actor_role": actor_role,
                "service": service,
                "action": action,
                "resource": resource,
                "outcome": outcome,
                "details": mask_dict(details or {}),
                "prev_hash": prev_hash,
            }
            canonical = json.dumps(entry_body, sort_keys=True, ensure_ascii=False)
            entry_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            entry = {**entry_body, "entry_hash": entry_hash}
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
            return entry

    def read_recent(self, limit: int = 50) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        with self._lock:
            lines = [ln.strip() for ln in self.path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        entries = [json.loads(ln) for ln in lines[-limit:]]
        entries.reverse()
        return entries

    def verify_chain(self) -> bool:
        """Verify that no audit entries were tampered with or deleted."""
        if not self.path.exists():
            return True
        prev_hash = "GENESIS"
        with self.path.open("r", encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                entry = json.loads(line)
                if entry.get("prev_hash") != prev_hash:
                    return False
                recorded_hash = entry.pop("entry_hash", None)
                canonical = json.dumps(entry, sort_keys=True, ensure_ascii=False)
                expected_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
                if recorded_hash != expected_hash:
                    return False
                prev_hash = recorded_hash
        return True

