from types import SimpleNamespace

from incident_state import IncidentStateStore


class BrokenRedis:
    def __getattr__(self, name):
        def fail(*args, **kwargs):
            raise ConnectionError("redis down")
        return fail


def _incident(incident_id, service="payment-service", status="ACTIVE"):
    return SimpleNamespace(incident_id=incident_id, service_name=service, severity="HIGH",
                           incident_type="API_ERROR_RATE", status=status,
                           incident_metadata={"source": "telemetry"}, incident_timestamp=None)


def test_memory_fallback_tracks_active_incidents():
    store = IncidentStateStore(client=BrokenRedis())
    store.upsert(_incident("a"))
    store.upsert(_incident("b", service="auth-service"))
    store.set_status("a", "payment-service", "RESOLVED")

    assert store.backend == "memory"
    assert [r["incident_id"] for r in store.list_active()] == ["b"]
    assert store.active_counts() == {"auth-service": 1}
    assert store.get("a")["status"] == "RESOLVED"


def test_cooldown_blocks_repeat_detections():
    store = IncidentStateStore(client=BrokenRedis())
    assert store.acquire_cooldown("auth-service", "API_ERROR_RATE", 60)
    assert not store.acquire_cooldown("auth-service", "API_ERROR_RATE", 60)
    store.clear_cooldown("auth-service", "API_ERROR_RATE")
    assert store.acquire_cooldown("auth-service", "API_ERROR_RATE", 60)


def test_redis_backend_stores_hash_and_publishes():
    fakeredis = __import__("pytest").importorskip("fakeredis")
    redis = fakeredis.FakeRedis(decode_responses=True)
    pubsub = redis.pubsub()
    pubsub.subscribe("cascadeiq:incident-events")
    store = IncidentStateStore(client=redis)
    workflow = SimpleNamespace(workflow_id="wf-1", status="TRIAGED", probable_cause="auth outage",
                               confidence=0.9, rca={"root_cause_service": "auth-service"})

    store.upsert(_incident("x"), workflow)

    assert store.backend == "redis"
    assert redis.hget("cascadeiq:incident:x", "root_cause_service") == "auth-service"
    assert redis.sismember("cascadeiq:incidents:active", "x")
    assert redis.sismember("cascadeiq:service:payment-service:active", "x")
    messages = [m for m in iter(pubsub.get_message, None) if m["type"] == "message"]
    assert messages and '"incident_id": "x"' in messages[-1]["data"]
