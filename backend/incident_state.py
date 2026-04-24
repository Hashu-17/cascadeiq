"""Live incident state kept in Redis.

PostgreSQL remains the system of record. Redis holds the hot operational view
used by the dashboard, the failure detector and the correlation engine:

  cascadeiq:incident:<id>            hash with status, service, workflow fields
  cascadeiq:incidents:active         set of active incident ids
  cascadeiq:service:<name>:active    set of active incident ids per service
  cascadeiq:cooldown:<service>:<kind> detector de-duplication keys (TTL)
  cascadeiq:incident-events          pub/sub channel for state changes

When Redis is unreachable the store degrades to process memory so the API
keeps working in local development and unit tests.
"""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone
from threading import Lock
from typing import Any

from redis_client import get_redis_client

logger = logging.getLogger(__name__)

PREFIX = "cascadeiq"
RETRY_SECONDS = 15
EVENTS_CHANNEL = f"{PREFIX}:incident-events"
ACTIVE_SET = f"{PREFIX}:incidents:active"


def _incident_key(incident_id: str) -> str:
    return f"{PREFIX}:incident:{incident_id}"


def _service_key(service: str) -> str:
    return f"{PREFIX}:service:{service}:active"


def _serialise(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (dict, list)):
        return json.dumps(value, default=str)
    return str(value)


class IncidentStateStore:
    def __init__(self, client=None) -> None:
        self._client = client
        self._memory: dict[str, dict[str, str]] = {}
        self._cooldowns: dict[str, float] = {}
        self._lock = Lock()
        self._retry_at = 0.0
        self.backend = "redis"

    def _redis(self):
        if time.monotonic() < self._retry_at:
            raise ConnectionError("redis unavailable, retry pending")
        if self._client is None:
            self._client = get_redis_client()
        return self._client

    def _fallback(self, exc: Exception) -> None:
        if self.backend != "memory":
            logger.warning("Redis incident state unavailable, using memory: %s", exc)
        self.backend = "memory"
        self._retry_at = time.monotonic() + RETRY_SECONDS

    def upsert(self, incident, workflow=None) -> dict[str, str]:
        fields = {
            "incident_id": incident.incident_id,
            "service_name": incident.service_name,
            "severity": incident.severity or "MEDIUM",
            "incident_type": incident.incident_type or "",
            "status": incident.status or "ACTIVE",
            "source": (incident.incident_metadata or {}).get("source", "api"),
            "trace_id": (incident.incident_metadata or {}).get("trace_id", ""),
            "incident_timestamp": _serialise(incident.incident_timestamp),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        if workflow is not None:
            fields.update({
                "workflow_id": workflow.workflow_id,
                "workflow_status": workflow.status or "",
                "probable_cause": workflow.probable_cause or "",
                "confidence": _serialise(workflow.confidence),
                "root_cause_service": (workflow.rca or {}).get("root_cause_service", ""),
            })
        self._write(fields)
        return fields

    def set_status(self, incident_id: str, service: str, status: str) -> None:
        self._write({
            "incident_id": incident_id,
            "service_name": service,
            "status": status,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })

    def _write(self, fields: dict[str, str]) -> None:
        incident_id = fields["incident_id"]
        service = fields["service_name"]
        active = fields.get("status") == "ACTIVE"
        try:
            client = self._redis()
            pipe = client.pipeline()
            pipe.hset(_incident_key(incident_id), mapping=fields)
            if active:
                pipe.sadd(ACTIVE_SET, incident_id)
                pipe.sadd(_service_key(service), incident_id)
            else:
                pipe.srem(ACTIVE_SET, incident_id)
                pipe.srem(_service_key(service), incident_id)
            pipe.publish(EVENTS_CHANNEL, json.dumps(fields))
            pipe.execute()
            self.backend = "redis"
        except Exception as exc:  # noqa: BLE001
            self._fallback(exc)
            with self._lock:
                self._memory.setdefault(incident_id, {}).update(fields)

    def get(self, incident_id: str) -> dict[str, str] | None:
        try:
            data = self._redis().hgetall(_incident_key(incident_id))
            return data or None
        except Exception as exc:  # noqa: BLE001
            self._fallback(exc)
            with self._lock:
                return dict(self._memory[incident_id]) if incident_id in self._memory else None

    def list_active(self, service: str | None = None) -> list[dict[str, str]]:
        try:
            client = self._redis()
            ids = client.smembers(_service_key(service) if service else ACTIVE_SET)
            pipe = client.pipeline()
            for incident_id in ids:
                pipe.hgetall(_incident_key(incident_id))
            records = [record for record in pipe.execute() if record]
        except Exception as exc:  # noqa: BLE001
            self._fallback(exc)
            with self._lock:
                records = [dict(r) for r in self._memory.values() if r.get("status") == "ACTIVE"]
            if service:
                records = [r for r in records if r.get("service_name") == service]
        return sorted(records, key=lambda r: r.get("incident_timestamp", ""), reverse=True)

    def active_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for record in self.list_active():
            name = record.get("service_name", "unknown")
            counts[name] = counts.get(name, 0) + 1
        return counts

    def acquire_cooldown(self, service: str, kind: str, seconds: int) -> bool:
        """Return True if no detection for service/kind fired within `seconds`."""
        key = f"{PREFIX}:cooldown:{service}:{kind}"
        try:
            acquired = self._redis().set(key, str(time.time()), nx=True, ex=max(1, seconds))
            return bool(acquired)
        except Exception as exc:  # noqa: BLE001
            self._fallback(exc)
            now = time.monotonic()
            with self._lock:
                expires = self._cooldowns.get(key, 0)
                if expires > now:
                    return False
                self._cooldowns[key] = now + seconds
                return True

    def clear_cooldown(self, service: str, kind: str) -> None:
        key = f"{PREFIX}:cooldown:{service}:{kind}"
        try:
            self._redis().delete(key)
        except Exception as exc:  # noqa: BLE001
            self._fallback(exc)
        with self._lock:
            self._cooldowns.pop(key, None)


incident_state = IncidentStateStore()
